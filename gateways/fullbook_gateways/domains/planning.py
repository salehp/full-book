"""Planning: the deterministic projection engine behind one tool. Read only.

The engine needs a few facts about each household and the return assumptions
for each portfolio. In an enterprise those would arrive as a nightly feed from
the banking, profile and product systems. Here the seeding step writes that
snapshot into the planning domain's own file, so this domain never reads
another domain's store.
"""

from __future__ import annotations

import json
import sqlite3
from datetime import date
from pathlib import Path
from typing import Annotated

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field

from ..calc import cashflow
from ..calc.projection import (
    MAX_YEARS,
    Assumption,
    GoalInput,
    HouseholdInputs,
    PlanningInputError,
    project,
)
from ..shapes import Envelope, Evidence, Projection
from ..storage import connect
from ..synth.model import Book
from ..text import money, percent, to_cents
from .common import PORTFOLIO_ID_PATTERN, READ_ONLY, HouseholdId, NotFound, unknown

DOMAIN = "planning"


def fill(conn: sqlite3.Connection, book: Book) -> None:
    conn.executescript(
        """
        CREATE TABLE household_inputs (household_id TEXT PRIMARY KEY, document TEXT NOT NULL);
        CREATE TABLE return_assumptions (
            portfolio_id TEXT PRIMARY KEY,
            name TEXT NOT NULL,
            risk_band TEXT NOT NULL,
            expected_return REAL NOT NULL,
            volatility REAL NOT NULL,
            fee_pct REAL NOT NULL,
            on_shelf INTEGER NOT NULL
        );
        """
    )
    firm_kinds = {f.name: f.kind for f in book.firms}
    for profile in book.profiles:
        hh = profile.household_id
        accounts = [a for a in book.accounts if a.household_id == hh]
        flow = cashflow.cash_flow(
            (t for t in book.transactions if t.household_id == hh), firm_kinds, book.as_of, months=24
        )
        sums = cashflow.totals(accounts)
        outside = sum(f.total for f in flow.flows) / 24
        document = {
            "household_id": hh,
            "primary_age": next(m.age for m in profile.members if m.role == "primary"),
            "risk_tolerance": profile.risk_tolerance,
            "liquid_cash": sums.liquid_cash / 100,
            "cds": [
                [a.balance_cents / 100, a.maturity_date.isoformat()]
                for a in accounts
                if a.kind == "cd" and a.maturity_date
            ],
            "investments_at_bank": sums.investments_at_bank / 100,
            "yearly_saving": round((flow.monthly_surplus - outside) * 12 / 100, 2),
            "goals": [g.model_dump(mode="json") for g in profile.goals],
            "commitments": [[c.amount, c.due_date.isoformat()] for c in profile.commitments],
        }
        conn.execute("INSERT INTO household_inputs VALUES (?, ?)", (hh, json.dumps(document)))
    conn.executemany(
        "INSERT INTO return_assumptions VALUES (?, ?, ?, ?, ?, ?, ?)",
        [
            (p.portfolio_id, p.name, p.risk_band, p.expected_return, p.volatility, p.fee_pct, int(p.on_shelf))
            for p in book.portfolios
        ],
    )


class PlanningStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def household(self, household_id: str) -> HouseholdInputs:
        with connect(self.path) as conn:
            row = conn.execute(
                "SELECT document FROM household_inputs WHERE household_id = ?", (household_id,)
            ).fetchone()
        if row is None:
            raise NotFound(household_id)
        doc = json.loads(row["document"])
        return HouseholdInputs(
            household_id=doc["household_id"],
            primary_age=doc["primary_age"],
            risk_tolerance=doc["risk_tolerance"],
            liquid_cash=doc["liquid_cash"],
            cds=[(amount, date.fromisoformat(day)) for amount, day in doc["cds"]],
            investments_at_bank=doc["investments_at_bank"],
            yearly_saving=doc["yearly_saving"],
            goals=[
                GoalInput(
                    goal_id=g["goal_id"],
                    kind=g["kind"],
                    label=g["label"],
                    target=g["target_amount"],
                    target_date=date.fromisoformat(g["target_date"]),
                    priority=g["priority"],
                )
                for g in doc["goals"]
            ],
            commitments=[(amount, date.fromisoformat(day)) for amount, day in doc["commitments"]],
        )

    def assumptions(self) -> dict[str, Assumption]:
        with connect(self.path) as conn:
            rows = conn.execute("SELECT * FROM return_assumptions ORDER BY portfolio_id").fetchall()
        return {
            r["portfolio_id"]: Assumption(
                portfolio_id=r["portfolio_id"],
                name=r["name"],
                risk_band=r["risk_band"],
                expected_return=r["expected_return"],
                volatility=r["volatility"],
                fee_pct=r["fee_pct"],
                on_shelf=bool(r["on_shelf"]),
            )
            for r in rows
        }


def _evidence(projection: Projection, portfolio_name: str, as_of: date) -> list[Evidence]:
    inputs = projection.inputs
    last_base, last_new = projection.baseline[-1], projection.proposed[-1]
    changed = inputs.invest_amount > 0 or inputs.monthly_contribution > 0
    if changed:
        parts = []
        if inputs.invest_amount > 0:
            parts.append(f"invest {money(to_cents(inputs.invest_amount))} in {portfolio_name}")
        if inputs.monthly_contribution > 0:
            parts.append(f"add {money(to_cents(inputs.monthly_contribution))} a month to {portfolio_name}")
        label = f"Projection over {inputs.years} years: {' and '.join(parts)}"
        value = (
            f"Projected total at this bank in {last_new.year}: {money(round(last_new.total) * 100)} "
            f"with the proposal, {money(round(last_base.total) * 100)} if nothing changes"
        )
    else:
        label = f"Projection over {inputs.years} years: no change"
        value = f"Projected total at this bank in {last_base.year}: {money(round(last_base.total) * 100)}"
    items = [
        Evidence(
            ref=f"planning:projection:{projection.projection_id}",
            label=label,
            value=value,
            source=DOMAIN,
            as_of=as_of,
        )
    ]
    for goal in projection.goal_results:
        if changed:
            chance = (
                f"{percent(goal.probability_proposed, 0)} with the proposal, "
                f"{percent(goal.probability_baseline, 0)} if nothing changes"
            )
        else:
            chance = f"{percent(goal.probability_baseline, 0)} if nothing changes"
        items.append(
            Evidence(
                ref=f"planning:goal:{projection.projection_id}:{goal.goal_id}",
                label=f"Chance of meeting goal: {goal.label}",
                value=chance,
                source=DOMAIN,
                as_of=as_of,
            )
        )
    return items


def build_server(store: PlanningStore, seed: int, as_of: date) -> FastMCP:
    mcp = FastMCP(
        "Harbourline planning engine",
        instructions=(
            "A deterministic planning engine. It projects a household's money and estimates the chance "
            "of meeting each goal, baseline against a proposal. It does the arithmetic so a model does "
            "not have to. The same inputs always give the same result. It changes nothing."
        ),
    )

    @mcp.tool(annotations=READ_ONLY)
    def project_plan(
        household_id: HouseholdId,
        invest_amount: Annotated[
            float,
            Field(description="Dollars to move from liquid cash into the portfolio today. 0 for no move.", ge=0),
        ],
        portfolio_id: Annotated[
            str | None,
            Field(
                pattern=PORTFOLIO_ID_PATTERN,
                description=(
                    "Portfolio for the invested money, for example MP-BAL. "
                    "Omit to use the on-shelf portfolio that matches the risk tolerance on record."
                ),
            ),
        ] = None,
        monthly_contribution: Annotated[
            float, Field(description="Dollars moved from cash into the portfolio each month.", ge=0)
        ] = 0,
        years: Annotated[int, Field(description=f"Years to project, 1 to {MAX_YEARS}.", ge=1, le=MAX_YEARS)] = 20,
    ) -> Envelope[Projection]:
        """Project a household's cash and investments year by year and estimate the chance of meeting each goal, with the proposal and if nothing changes."""
        try:
            household = store.household(household_id)
        except NotFound:
            raise unknown("household", household_id, DOMAIN) from None
        assumptions = store.assumptions()
        try:
            projection = project(
                household, assumptions, invest_amount, portfolio_id, monthly_contribution, years, seed, as_of
            )
        except PlanningInputError as exc:
            raise ToolError(str(exc)) from None
        if portfolio_id is not None:
            name = assumptions[portfolio_id].name
        else:
            name = next(a.name for a in assumptions.values() if a.on_shelf and a.risk_band == household.risk_tolerance)
        return Envelope[Projection](data=projection, evidence=_evidence(projection, name, as_of))

    return mcp
