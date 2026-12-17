"""The insight scan and the overnight job, over the real generated book."""

from __future__ import annotations

from datetime import date

import pytest

from fullbook.agents.insight_graph import KIND_ORDER, detect_signals
from fullbook.agents.records import read_household
from fullbook.domain.models import Lane, PlanStatus
from fullbook.domain.runtime import RunContext
from fullbook.jobs.overnight import FIXED_HOUSEHOLDS, choose_households, run_overnight, summary
from fullbook.tools.catalogue import CATALOGUE

from .test_agents_support import FIXED, count, real_agents

AS_OF = date(2026, 12, 15)


@pytest.fixture
def agents(tmp_path):
    return real_agents(tmp_path)


async def signals_for(agents, household_id: str):
    run = RunContext(run_id="test-signals", household_id=household_id)
    records = await read_household(agents.runtime.tools.as_actor("agent:insight"), run, household_id)
    return detect_signals(records, AS_OF)


async def test_signals_are_found_in_code_from_the_records(agents):
    found = await signals_for(agents, "HH-0007")

    by_kind = {f.signal.kind: f for f in found}
    assert list(by_kind) == ["money_in_motion", "maturing_deposit", "idle_cash", "upcoming_commitment", "life_event"]
    flow = by_kind["money_in_motion"].signal
    assert (flow.counterparty, flow.monthly_amount, flow.months, flow.amount) == (
        "Larkspur Securities",
        2500,
        24,
        60_000,
    )
    deposit = by_kind["maturing_deposit"].signal
    assert (deposit.amount, deposit.date, deposit.days) == (85_000, date(2027, 1, 20), 36)
    assert by_kind["idle_cash"].signal.amount == 214_000
    tuition = by_kind["upcoming_commitment"].signal
    assert (tuition.amount, tuition.date) == (48_000, date(2027, 8, 15))
    # Each signal carries the records it was found in.
    assert [e.ref for e in by_kind["maturing_deposit"].evidence] == ["banking:account:ACC-00028"]
    assert all(f.evidence for f in found)


async def test_a_stale_record_is_the_first_signal_for_hh0019(agents):
    found = await signals_for(agents, "HH-0019")

    assert found[0].signal.kind == "stale_record"
    assert found[0].signal.date == date(2025, 6, 2) and found[0].signal.days > 365
    assert [e.ref for e in found[0].evidence] == ["profile:kyc:HH-0019"]


def test_the_five_fixed_households_are_always_planned():
    scores = {f"HH-{n:04d}": float(n) for n in range(1, 61)}  # HH-0060 scores highest

    chosen = choose_households(scores, top=12)

    assert len(chosen) == 12 and set(FIXED_HOUSEHOLDS) <= set(chosen)
    assert chosen == sorted(chosen, key=lambda hh: -scores[hh])
    assert "HH-0060" in chosen and "HH-0001" not in chosen
    # A small `top` still plans the five the demo depends on.
    assert sorted(choose_households(scores, top=3)) == sorted(FIXED_HOUSEHOLDS)


async def test_the_overnight_job_prepares_at_least_12_plans_including_the_five_fixed_households(agents):
    stores = agents.runtime.stores

    result = await run_overnight(agents, top=12)

    assert result.failed is None and result.households_scanned == 40
    planned = {p.household_id: p for p in result.plans}
    assert len(planned) >= 12 and set(FIXED) <= set(planned)
    assert "HH-0055" not in planned  # already advised, so not in the overnight queue
    assert all(p.status in (PlanStatus.ready, PlanStatus.needs_data, PlanStatus.held) for p in result.plans)
    assert {hh: (planned[hh].lane, planned[hh].status) for hh in FIXED} == {
        "HH-0007": (Lane.fast, PlanStatus.ready),
        "HH-0019": (Lane.data_request, PlanStatus.needs_data),
        "HH-0023": (Lane.hold, PlanStatus.held),
        "HH-0031": (Lane.full_review, PlanStatus.ready),
        "HH-0042": (Lane.full_review, PlanStatus.ready),
    }
    assert "PLAN-0007-1" in summary(result)

    # Every plan stopped at the advisor. Nothing was approved or released overnight.
    assert all(r.status == "waiting_approval" for r in await stores.runs.list_runs(kind="plan"))
    assert await stores.audit.count("draft.released") == 0
    assert await stores.audit.count("approval.recorded") == 0

    # The morning queue: highest score first, with the insight that put each household there.
    queue = await agents.book.queue()
    assert [item.plan_id for item in queue] == [p.plan_id for p in sorted(result.plans, key=lambda p: -p.score.score)]
    assert queue[0].household_id == "HH-0007" and "Larkspur Securities" in queue[0].why
    marchetti = next(item for item in queue if item.household_id == "HH-0019")
    assert marchetti.insight_kinds[0] == "stale_record" and "2025-06-02" in marchetti.why
    assert all(item.why != "Prepared on request" and item.city for item in queue)


async def test_the_insight_scan_stores_cards_with_their_evidence_and_only_reads(agents):
    stores = agents.runtime.stores

    scan = await agents.insights.scan()

    assert scan.failed is None and len(scan.households) == 40 and len(scan.scores) == 40
    assert not any(h.covered for h in scan.households)
    stored = await stores.insights.list_insights()
    assert stored and {i.insight_id for i in stored} == {i.insight_id for i in scan.insights}
    assert {i.kind for i in stored} == set(KIND_ORDER)
    assert [i.score for i in stored] == sorted((i.score for i in stored), reverse=True)

    registry = await stores.evidence.refs(scan.run_id)
    for insight in stored:
        assert insight.headline and insight.detail
        assert insight.evidence and {e.ref for e in insight.evidence} <= registry
        assert insight.score == scan.scores[insight.household_id].score

    events = await stores.audit.for_run(scan.run_id)
    assert events[0].kind == "run.started" and events[-1].kind == "run.completed"
    assert count(events, "insight.created") == len(stored)
    assert count(events, "model.called") == len(stored)
    called = {e.payload["tool"] for e in events if e.kind == "tool.called"}
    assert called == {
        "profile.list_book",
        "profile.get_profile",
        "banking.get_accounts",
        "banking.get_cash_flow_summary",
        "scoring.score_household",
    }
    assert not any(CATALOGUE[tool].writes for tool in called)
    assert (await stores.runs.get(scan.run_id)).kind == "insight"

    # A second scan replaces the cards. It does not add a second set.
    await agents.insights.scan()
    assert len(await stores.insights.list_insights()) == len(stored)


def test_a_claude_model_is_asked_for_structured_output_without_a_forced_tool_call(monkeypatch):
    """Current Claude models refuse a forced tool call. LangChain warns when it has to fall back from one."""
    import warnings

    from fullbook.agents.runtime import structured_model
    from fullbook.config import get_settings
    from fullbook.model.schemas import CheckerReport, InsightText

    monkeypatch.setenv("MODEL_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    get_settings.cache_clear()

    with warnings.catch_warnings():
        warnings.simplefilter("error")  # building the model makes no network call
        for role, schema in (("checker", CheckerReport), ("insight", InsightText)):
            assert structured_model(role, "anthropic", schema) is not None
    scripted = structured_model("insight", "scripted", InsightText)
    assert scripted is not None
