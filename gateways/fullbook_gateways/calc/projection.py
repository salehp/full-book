"""The planning engine: a deterministic projection and a seeded simulation.

Pure Python, no storage. The same inputs and seed always give the same
projection and the same projection id. The method is simple on purpose and is
described in plain words in the `method` string of every result.
"""

from __future__ import annotations

import hashlib
import json
import math
import random
from dataclasses import dataclass
from datetime import date

from ..shapes import GoalResult, Projection, ProjectionInputs, ProjectionPoint
from ..text import money, percent

CASH_RATE = 0.02  # yearly rate paid on cash
CASH_RATE_SPREAD = 0.01  # how much that rate varies from year to year
SAVING_SPREAD = 0.15  # how much yearly saving varies
PATHS = 2_000
MAX_YEARS = 40
MAX_GOAL_YEARS = 50
POT_GOALS = ("retirement", "legacy")  # a target for the pot; nothing is paid out


class PlanningInputError(ValueError):
    """The inputs cannot be projected. The message is safe to show."""


@dataclass(frozen=True)
class GoalInput:
    goal_id: str
    kind: str
    label: str
    target: float
    target_date: date
    priority: int


@dataclass(frozen=True)
class HouseholdInputs:
    """What the engine knows about a household. Money is in dollars."""

    household_id: str
    primary_age: int
    risk_tolerance: str
    liquid_cash: float
    cds: list[tuple[float, date]]  # balance, maturity date
    investments_at_bank: float
    yearly_saving: float  # income less spending less transfers to outside firms
    goals: list[GoalInput]
    commitments: list[tuple[float, date]]  # amount, due date


@dataclass(frozen=True)
class Assumption:
    portfolio_id: str
    name: str
    risk_band: str
    expected_return: float
    volatility: float
    fee_pct: float
    on_shelf: bool

    @property
    def net_return(self) -> float:
        return self.expected_return - self.fee_pct


@dataclass(frozen=True)
class _Timeline:
    """A household's future, laid out in yearly steps from the as-of date."""

    cash: float
    investments: float
    yearly_saving: float
    saving_until: int  # last step in which saving is added
    cds_at: dict[int, float]
    commitments_at: dict[int, float]
    goals_at: dict[int, list[GoalInput]]


def projection_id(
    seed: int,
    as_of: date,
    household_id: str,
    invest_amount: float,
    portfolio_id: str | None,
    monthly_contribution: float,
    years: int,
) -> str:
    key = json.dumps(
        [
            seed,
            as_of.isoformat(),
            household_id,
            round(invest_amount * 100),
            portfolio_id,
            round(monthly_contribution * 100),
            years,
        ]
    )
    return "PRJ-" + hashlib.sha256(key.encode("utf-8")).hexdigest()[:10].upper()


def project(
    household: HouseholdInputs,
    assumptions: dict[str, Assumption],
    invest_amount: float,
    portfolio_id: str | None,
    monthly_contribution: float,
    years: int,
    seed: int,
    as_of: date,
) -> Projection:
    if not 1 <= years <= MAX_YEARS:
        raise PlanningInputError(f"years must be between 1 and {MAX_YEARS}.")
    if invest_amount < 0 or monthly_contribution < 0:
        raise PlanningInputError("invest_amount and monthly_contribution cannot be negative.")
    if invest_amount > household.liquid_cash:
        raise PlanningInputError(
            f"invest_amount {money(round(invest_amount * 100))} is more than the liquid cash on hand, "
            f"{money(round(household.liquid_cash * 100))}."
        )
    if portfolio_id is not None and portfolio_id not in assumptions:
        raise PlanningInputError(f"No portfolio with id {portfolio_id}. Known ids: {', '.join(sorted(assumptions))}.")

    # Money already invested at the bank is assumed to sit in the on-shelf
    # portfolio that matches the risk tolerance on record.
    matched = next(a for a in assumptions.values() if a.on_shelf and a.risk_band == household.risk_tolerance)
    chosen = assumptions[portfolio_id] if portfolio_id is not None else matched

    def step_of(day: date) -> int:
        return max(1, math.ceil((day - as_of).days / 365.25))

    goals = sorted(household.goals, key=lambda g: g.priority)
    retirement_steps = [step_of(g.target_date) for g in goals if g.kind == "retirement"]
    timeline = _Timeline(
        cash=household.liquid_cash,
        investments=household.investments_at_bank,
        yearly_saving=household.yearly_saving,
        saving_until=min(retirement_steps) if retirement_steps else MAX_GOAL_YEARS,
        cds_at=_by_step((step_of(d), amount) for amount, d in household.cds),
        commitments_at=_by_step((step_of(d), amount) for amount, d in household.commitments),
        goals_at={},
    )
    for goal in goals:
        timeline.goals_at.setdefault(min(step_of(goal.target_date), MAX_GOAL_YEARS), []).append(goal)

    yearly_contribution = monthly_contribution * 12
    calm = [(0.0, 0.0, 0.0)] * years
    baseline_points, _ = _walk(timeline, matched, matched, 0.0, 0.0, calm)
    proposed_points, _ = _walk(timeline, matched, chosen, invest_amount, yearly_contribution, calm)

    # The simulation. Both cases see the same random draws, and the draws depend
    # only on the seed and the household, so the baseline is the same every time.
    horizon = max(timeline.goals_at, default=0)
    met_baseline = dict.fromkeys((g.goal_id for g in goals), 0)
    met_proposed = dict.fromkeys((g.goal_id for g in goals), 0)
    changed = invest_amount > 0 or yearly_contribution > 0
    rng = random.Random(f"{seed}:{household.household_id}:simulation")
    for _ in range(PATHS if horizon else 0):
        draws = [(rng.gauss(0, 1), rng.gauss(0, 1), rng.gauss(0, 1)) for _ in range(horizon)]
        _, met = _walk(timeline, matched, matched, 0.0, 0.0, draws, keep_points=False)
        for goal_id in met:
            met_baseline[goal_id] += 1
        if changed:
            _, met = _walk(timeline, matched, chosen, invest_amount, yearly_contribution, draws, keep_points=False)
        for goal_id in met:
            met_proposed[goal_id] += 1

    def points(rows: list[tuple[float, float, float]]) -> list[ProjectionPoint]:
        return [
            ProjectionPoint(
                year=as_of.year + step,
                age=household.primary_age + step,
                liquid_cash=round(cash, 2),
                invested=round(invested, 2),
                total=round(total, 2),
            )
            for step, (cash, invested, total) in enumerate(rows)
        ]

    return Projection(
        projection_id=projection_id(
            seed, as_of, household.household_id, invest_amount, portfolio_id, monthly_contribution, years
        ),
        household_id=household.household_id,
        inputs=ProjectionInputs(
            invest_amount=invest_amount,
            portfolio_id=portfolio_id,
            monthly_contribution=monthly_contribution,
            years=years,
        ),
        baseline=points(baseline_points),
        proposed=points(proposed_points),
        goal_results=[
            GoalResult(
                goal_id=g.goal_id,
                label=g.label,
                probability_baseline=round(met_baseline[g.goal_id] / PATHS, 3),
                probability_proposed=round(met_proposed[g.goal_id] / PATHS, 3),
            )
            for g in goals
        ],
        method=_method(household, matched, chosen, as_of),
        seed=seed,
    )


def _by_step(pairs) -> dict[int, float]:
    out: dict[int, float] = {}
    for step, amount in pairs:
        out[step] = out.get(step, 0.0) + amount
    return out


def _walk(
    timeline: _Timeline,
    held: Assumption,
    chosen: Assumption,
    invest: float,
    yearly_contribution: float,
    draws: list[tuple[float, float, float]],
    keep_points: bool = True,
) -> tuple[list[tuple[float, float, float]], list[str]]:
    """Walk one path, one year at a time. Returns the yearly points and the goals met.

    Each draw is (market, cash rate, saving) in standard deviations. All zeros
    gives the expected path.
    """
    cash = timeline.cash - invest
    old = timeline.investments  # already invested at the bank
    new = invest  # the money this proposal moves
    locked = sum(timeline.cds_at.values())  # certificates of deposit not yet matured
    points = [(cash, old + new, cash + old + new + locked)] if keep_points else []
    met: list[str] = []

    for step, (market, cash_draw, saving_draw) in enumerate(draws, start=1):
        cash *= 1 + max(0.0, CASH_RATE + CASH_RATE_SPREAD * cash_draw)
        old *= 1 + max(-0.95, held.net_return + held.volatility * market)
        new *= 1 + max(-0.95, chosen.net_return + chosen.volatility * market)

        matured = timeline.cds_at.get(step)
        if matured:
            cash += matured
            locked -= matured

        if step <= timeline.saving_until:
            cash += timeline.yearly_saving * (1 + SAVING_SPREAD * saving_draw)
            moved = min(yearly_contribution, max(cash, 0.0))
            cash -= moved
            new += moved

        paid_out = timeline.commitments_at.get(step, 0.0)
        for goal in timeline.goals_at.get(step, ()):
            available = cash + old + new - paid_out
            if available >= goal.target:
                met.append(goal.goal_id)
            if goal.kind not in POT_GOALS:
                paid_out += min(goal.target, max(available, 0.0))

        cash -= paid_out
        if cash < 0:  # cash has run out: take the rest from invested money
            invested = old + new
            taken = min(-cash, invested)
            if invested > 0:
                old *= 1 - taken / invested
                new *= 1 - taken / invested
            cash = 0.0

        if keep_points:
            points.append((cash, old + new, cash + old + new + locked))
    return points, met


def _method(household: HouseholdInputs, held: Assumption, chosen: Assumption, as_of: date) -> str:
    saving = money(round(household.yearly_saving) * 100)
    return (
        f"Yearly steps from {as_of.isoformat()}. Only money held at this bank is counted. "
        f"Cash earns {percent(CASH_RATE)} a year. "
        f"Each year adds {saving} of saving: income less spending less transfers to outside firms, "
        f"averaged over the last 24 months. Saving stops at the retirement date. "
        f"Money moved by this proposal earns the expected return of {chosen.name} less its fee "
        f"({percent(chosen.expected_return)} less {percent(chosen.fee_pct, 2)}). "
        f"Money already invested at the bank is assumed to be in {held.name}. "
        f"Certificates of deposit join cash when they mature. Known payments come out of cash when due. "
        f"The yearly figures are the expected path. "
        f"The chance of meeting each goal comes from {PATHS:,} simulated paths, seeded so the result "
        f"repeats, with the same paths for the baseline and the proposal. On each path the market "
        f"return varies by the portfolio's volatility, the cash rate by {percent(CASH_RATE_SPREAD)} "
        f"and saving by {percent(SAVING_SPREAD, 0)}. A goal is met on a path when cash and invested "
        f"money at its date cover the target. Education, home and other goals are then paid out. "
        f"Retirement and legacy goals are a target for the pot. "
        f"Inflation, tax and spending in retirement are not modelled. "
        f"This is a planning simulation, not a forecast."
    )
