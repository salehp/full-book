"""The insight scan: why a household is worth an advisor's time.

    list_book -> detect -> write

- list_book   the uncovered households, from the profile gateway
- detect      read each household's records and find signals in code; score it
- write       the insight model writes the headline and detail of each card

A signal is always found by code from tool results. The model only chooses the
words, and each card is stored with the evidence its signal came from.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import date
from typing import Any, TypedDict

from langgraph.graph import END, START, StateGraph

from fullbook.domain.gateway_types import Evidence, HouseholdSummary, Score
from fullbook.domain.models import Insight, RunInfo
from fullbook.domain.runtime import RunContext
from fullbook.governance.policy import R1, RecordFreshParameters, RuleBook, load_rules
from fullbook.model.factory import SCRIPTED
from fullbook.model.prompts import insight_messages
from fullbook.model.schemas import InsightSignal, InsightText
from fullbook.telemetry import span, traced_node

from .book import latest_plan
from .records import HouseholdRecords, cash_above_floor, flow_ref, maturing_deposits, read_household
from .runtime import Runtime, new_run_id, now, structured_model

log = logging.getLogger(__name__)

INSIGHT = "agent:insight"

# What counts as a signal. The stale-record age and the cash floor come from the policy rules.
IDLE_CASH_MIN_ABOVE_FLOOR = 50_000  # dollars of liquid cash above the cash floor
LIFE_EVENT_WINDOW_DAYS = 365  # a life event this recent
COMMITMENT_WINDOW_DAYS = 365  # a commitment due this soon
COMMITMENT_MIN_AMOUNT = 20_000  # and at least this large

# Cards for one household are listed in this order. The first is the queue's "why".
KIND_ORDER = ("stale_record", "money_in_motion", "maturing_deposit", "idle_cash", "upcoming_commitment", "life_event")

CONCURRENCY = 6  # households read, and cards written, at the same time


@dataclass(frozen=True)
class Found:
    """One signal with the evidence it was found in."""

    signal: InsightSignal
    evidence: list[Evidence]


def detect_signals(records: HouseholdRecords, as_of: date, rules: RuleBook | None = None) -> list[Found]:
    """Every signal in one household's records, in KIND_ORDER. Plain code, no model."""
    rules = rules or load_rules()
    hh, name = records.household_id, records.profile.name
    profile, accounts, cash_flow = records.profile, records.accounts, records.cash_flow
    found: list[Found] = []

    def add(kind: str, refs: list[str], **facts: Any) -> None:
        signal = InsightSignal(kind=kind, household_id=hh, household_name=name, **facts)  # type: ignore[arg-type]
        found.append(Found(signal, records.evidence_for(*refs)))

    # The customer record is older than rule R1 allows.
    age = (as_of - profile.kyc_reviewed_on).days
    if age > rules.parameters(R1, RecordFreshParameters).max_age_days:
        add("stale_record", [f"profile:kyc:{hh}"], date=profile.kyc_reviewed_on, days=age)

    # Money leaving every month for an investment firm that is not this bank.
    for flow in sorted(cash_flow.external_investment_flows, key=lambda f: -f.total):
        ref = flow_ref(records.refs, hh, flow.counterparty)
        add(
            "money_in_motion",
            ([ref] if ref else []) + [f"banking:cashflow:{hh}:held_away"],
            amount=flow.total,
            counterparty=flow.counterparty,
            monthly_amount=flow.monthly_average,
            months=flow.months_observed,
        )

    # A certificate of deposit that matures soon.
    for account in maturing_deposits(records, as_of):
        assert account.maturity_date is not None
        add(
            "maturing_deposit",
            [f"banking:account:{account.account_id}"],
            amount=account.balance,
            label=account.name,
            date=account.maturity_date,
            days=(account.maturity_date - as_of).days,
        )

    # Liquid cash well above six months of spending plus near commitments.
    spending = cash_flow.monthly_spending_avg
    if cash_above_floor(records, as_of, rules) >= IDLE_CASH_MIN_ABOVE_FLOOR:
        add(
            "idle_cash",
            [f"banking:totals:{hh}:liquid_cash", f"banking:cashflow:{hh}:spending"],
            amount=accounts.total_liquid_cash,
            months=round(accounts.total_liquid_cash / spending, 1) if spending else None,
        )

    # A large payment the customer has told the bank about.
    for commitment in profile.commitments:
        days = (commitment.due_date - as_of).days
        if 0 <= days <= COMMITMENT_WINDOW_DAYS and commitment.amount >= COMMITMENT_MIN_AMOUNT:
            add(
                "upcoming_commitment",
                [f"profile:commitment:{commitment.commitment_id}"],
                amount=commitment.amount,
                label=commitment.label,
                date=commitment.due_date,
                days=days,
            )

    # A recent life event.
    for event in profile.life_events:
        days = (as_of - event.date).days
        if 0 <= days <= LIFE_EVENT_WINDOW_DAYS:
            add("life_event", [f"profile:life_event:{event.event_id}"], label=event.label, date=event.date, days=days)

    return found


def insight_ids(household_id: str, found: list[Found]) -> list[str]:
    """Stable ids, so a second scan replaces a household's cards. They sort in KIND_ORDER."""
    number = household_id.removeprefix("HH-")
    seen: dict[str, int] = {}
    ids = []
    for item in found:
        kind = item.signal.kind
        seen[kind] = seen.get(kind, 0) + 1
        ids.append(f"INS-{number}-{KIND_ORDER.index(kind) + 1}-{kind}-{seen[kind]}")
    return ids


class InsightState(TypedDict, total=False):
    run_id: str
    provider: str
    households: list[dict[str, Any]]  # HouseholdSummary, uncovered only
    scores: dict[str, dict[str, Any]]  # household_id -> Score
    found: list[dict[str, Any]]  # {"insight_id", "signal", "evidence", "score"}
    insight_ids: list[str]


@dataclass
class ScanResult:
    run_id: str
    households: list[HouseholdSummary] = field(default_factory=list)
    scores: dict[str, Score] = field(default_factory=dict)
    insights: list[Insight] = field(default_factory=list)
    failed: str | None = None


class _Nodes:
    def __init__(self, runtime: Runtime) -> None:
        self.rt = runtime
        self.tools = runtime.tools.as_actor(INSIGHT)  # every read of the scan is made as the insight agent

    async def list_book(self, state: InsightState) -> InsightState:
        run = RunContext(run_id=state["run_id"])
        await self.rt.audit.write("step.started", run, INSIGHT, {"step": "scan"})
        envelope = await self.tools.call("profile.list_book", {"covered": False}, run)
        return {"households": [household.model_dump(mode="json") for household in envelope.data]}

    async def detect(self, state: InsightState) -> InsightState:
        as_of = self.rt.settings.as_of_date
        limit = asyncio.Semaphore(CONCURRENCY)

        async def one(household: dict[str, Any]) -> tuple[Score, list[dict[str, Any]]]:
            hh = household["household_id"]
            async with limit:
                records = await read_household(self.tools, RunContext(run_id=state["run_id"], household_id=hh), hh)
            assert records.score is not None
            found = detect_signals(records, as_of)
            return records.score, [
                {
                    "insight_id": insight_id,
                    "signal": item.signal.model_dump(mode="json"),
                    "evidence": [e.model_dump(mode="json") for e in item.evidence],
                    "score": records.score.score,
                }
                for insight_id, item in zip(insight_ids(hh, found), found, strict=True)
            ]

        results = await asyncio.gather(*(one(h) for h in state["households"]))
        return {
            "scores": {score.household_id: score.model_dump(mode="json") for score, _ in results},
            "found": [item for _, items in results for item in items],
        }

    async def write(self, state: InsightState) -> InsightState:
        provider = state["provider"]
        model = structured_model("insight", provider, InsightText)
        limit = asyncio.Semaphore(CONCURRENCY)

        async def one(item: dict[str, Any]) -> str:
            signal = InsightSignal.model_validate(item["signal"])
            run = RunContext(run_id=state["run_id"], household_id=signal.household_id)
            async with limit:
                reply = await self.rt.invoke_model(
                    model, insight_messages(signal), run=run, actor=INSIGHT, role="insight", provider=provider
                )
            words = reply.get("parsed")
            if not isinstance(words, InsightText):
                raise ValueError(f"The insight model did not return a card for {item['insight_id']}.")
            plan = await latest_plan(self.rt.stores, signal.household_id)
            insight = Insight(
                insight_id=item["insight_id"],
                household_id=signal.household_id,
                household_name=signal.household_name,
                kind=signal.kind,
                headline=" ".join(words.headline.split()),
                detail=" ".join(words.detail.split()),
                amount=signal.amount,
                evidence=[Evidence.model_validate(e) for e in item["evidence"]],
                score=item["score"],
                plan_id=plan.plan_id if plan else None,
                created_at=now(),
            )
            await self.rt.stores.insights.save(insight)
            await self.rt.audit.write(
                "insight.created",
                run,
                INSIGHT,
                {"insight_id": insight.insight_id, "kind": insight.kind, "headline": insight.headline},
            )
            return insight.insight_id

        return {"insight_ids": list(await asyncio.gather(*(one(item) for item in state["found"])))}


def build_insight_graph(runtime: Runtime):
    nodes = _Nodes(runtime)
    graph = StateGraph(InsightState)
    for name in ("list_book", "detect", "write"):
        graph.add_node(name, traced_node("insight", name, getattr(nodes, name)))
    graph.add_edge(START, "list_book")
    graph.add_edge("list_book", "detect")
    graph.add_edge("detect", "write")
    graph.add_edge("write", END)
    # No checkpointer: the scan has no pause, and running it again replaces its own cards.
    return graph.compile()


class InsightScanner:
    def __init__(self, runtime: Runtime) -> None:
        self._rt = runtime
        self.graph = build_insight_graph(runtime)

    async def scan(self, provider: str | None = None) -> ScanResult:
        """Scan every uncovered household. A failure is recorded and reported, not raised."""
        provider = self._rt.provider(provider)
        stores = self._rt.stores
        run = RunInfo(
            run_id=new_run_id(),
            kind="insight",
            status="running",
            mode="scripted" if provider == SCRIPTED else "live",
            started_at=now(),
        )
        ctx = RunContext(run_id=run.run_id)
        await stores.runs.save(run)
        await self._rt.audit.write("run.started", ctx, INSIGHT, {"kind": "insight", "mode": run.mode})
        try:
            with span("insight.scan", ctx, {"fullbook.run.mode": run.mode}):
                state = await self.graph.ainvoke({"run_id": run.run_id, "provider": provider})
        except Exception as exc:  # the run must end in a recorded state
            log.exception("insight scan %s failed", run.run_id)
            message = f"{type(exc).__name__}: {exc}"
            await self._rt.audit.write("run.failed", ctx, INSIGHT, {"error": message})
            await stores.runs.save(run.model_copy(update={"status": "failed", "finished_at": now()}))
            return ScanResult(run_id=run.run_id, failed=message)
        await self._rt.audit.write("run.completed", ctx, INSIGHT, {"insights": len(state["insight_ids"])})
        await stores.runs.save(run.model_copy(update={"status": "completed", "finished_at": now()}))
        wanted = set(state["insight_ids"])
        return ScanResult(
            run_id=run.run_id,
            households=[HouseholdSummary.model_validate(h) for h in state["households"]],
            scores={hh: Score.model_validate(s) for hh, s in state["scores"].items()},
            insights=[i for i in await stores.insights.list_insights() if i.insight_id in wanted],
        )
