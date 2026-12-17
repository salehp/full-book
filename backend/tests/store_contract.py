"""One set of checks that both the in-memory and the Postgres stores must pass.

`prefix` keeps ids unique, so the same checks can run against a shared database.
"""

from __future__ import annotations

from fullbook.domain.models import PlanStatus
from fullbook.stores import Stores

from .factories import make_answer, make_approval, make_event, make_evidence, make_insight, make_plan, make_run


async def check_plans(stores: Stores, prefix: str) -> None:
    hh = f"HH-{prefix}"
    first_id = await stores.plans.next_plan_id(hh)
    assert first_id == f"PLAN-{prefix}-1"
    first = make_plan(first_id, hh, f"{prefix}-run-1", minutes=0)
    await stores.plans.save(first)
    second_id = await stores.plans.next_plan_id(hh)
    assert second_id == f"PLAN-{prefix}-2"
    second = make_plan(second_id, hh, f"{prefix}-run-2", minutes=5, status=PlanStatus.needs_data)
    await stores.plans.save(second)

    assert await stores.plans.get(first_id) == first
    assert await stores.plans.get(f"PLAN-{prefix}-9") is None
    assert (await stores.plans.get_by_run(f"{prefix}-run-2")).plan_id == second_id
    assert [p.plan_id for p in await stores.plans.list_plans(household_id=hh)] == [second_id, first_id]
    assert (await stores.plans.latest_for_household(hh)).plan_id == second_id
    assert [p.plan_id for p in await stores.plans.list_plans(household_id=hh, statuses=["ready"])] == [first_id]

    edited = first.model_copy(update={"version": 2, "status": PlanStatus.approved, "headline": "Edited"})
    await stores.plans.save(edited)
    stored = await stores.plans.get(first_id)
    assert (stored.version, stored.status, stored.headline) == (2, PlanStatus.approved, "Edited")
    assert len(await stores.plans.list_plans(household_id=hh)) == 2
    assert await stores.plans.count() >= 2


async def check_runs(stores: Stores, prefix: str) -> None:
    run = make_run(f"{prefix}-run-a", minutes=0, started_by="advisor-1")  # the person who started it is kept
    await stores.runs.save(run)
    await stores.runs.save(make_run(f"{prefix}-run-b", minutes=1, kind="ask"))
    assert await stores.runs.get(run.run_id) == run
    assert await stores.runs.get(f"{prefix}-nope") is None

    finished = run.model_copy(
        update={"status": "waiting_approval", "plan_id": f"PLAN-{prefix}-1", "finished_at": run.started_at}
    )
    await stores.runs.save(finished)
    assert await stores.runs.get(run.run_id) == finished
    plan_runs = [r.run_id for r in await stores.runs.list_runs(kind="plan") if r.run_id.startswith(prefix)]
    assert plan_runs == [run.run_id]
    waiting = await stores.runs.list_runs(status="waiting_approval")
    assert run.run_id in [r.run_id for r in waiting]


async def check_insights(stores: Stores, prefix: str) -> None:
    hh = f"HH-{prefix}"
    await stores.insights.save(make_insight(f"{prefix}-low", hh, 40.0))
    await stores.insights.save(make_insight(f"{prefix}-high", hh, 90.0))
    await stores.insights.save(make_insight(f"{prefix}-other", f"HH-{prefix}-x", 70.0))
    assert [i.insight_id for i in await stores.insights.list_insights(household_id=hh)] == [
        f"{prefix}-high",
        f"{prefix}-low",
    ]
    ours = [i.insight_id for i in await stores.insights.list_insights() if i.insight_id.startswith(prefix)]
    assert ours == [f"{prefix}-high", f"{prefix}-other", f"{prefix}-low"]

    await stores.insights.link_plan(hh, f"PLAN-{prefix}-1")
    assert (await stores.insights.get(f"{prefix}-high")).plan_id == f"PLAN-{prefix}-1"
    assert (await stores.insights.get(f"{prefix}-other")).plan_id is None
    assert await stores.insights.get(f"{prefix}-nope") is None


async def check_approvals(stores: Stores, prefix: str) -> None:
    plan_id = f"PLAN-{prefix}-1"
    first = await stores.approvals.record(make_approval(plan_id))
    assert first.decision == "approved"
    # A resumed graph tries again. Nothing changes, whatever it sends.
    again = await stores.approvals.record(make_approval(plan_id, decision="rejected", approval_id=f"APR-{prefix}-2"))
    assert again == first
    assert await stores.approvals.get_for_plan(plan_id) == first
    assert await stores.approvals.get_for_plan(f"PLAN-{prefix}-9") is None
    assert [a.plan_id for a in await stores.approvals.list_approvals() if a.plan_id == plan_id] == [plan_id]


async def check_evidence(stores: Stores, prefix: str) -> None:
    run_id = f"{prefix}-run"
    cash = make_evidence("banking:totals:HH-1:liquid_cash", "$214,000")
    risk = make_evidence("profile:risk:HH-1", "balanced")
    await stores.evidence.add(run_id, [cash, risk])
    await stores.evidence.add(run_id, [])
    assert await stores.evidence.refs(run_id) == {cash.ref, risk.ref}
    assert await stores.evidence.all(run_id) == {cash.ref: cash, risk.ref: risk}
    assert await stores.evidence.get_many(run_id, [risk.ref, "never:read:this"]) == {risk.ref: risk}
    assert await stores.evidence.get_many(run_id, []) == {}
    assert await stores.evidence.refs(f"{prefix}-other-run") == set()

    # The registry is insert only. A ref read again, in the same call or a later one, keeps its first value:
    # the plan's statements were checked against that value.
    newer = make_evidence(cash.ref, "$215,000")
    await stores.evidence.add(run_id, [cash, newer])
    await stores.evidence.add(run_id, [newer])
    assert (await stores.evidence.all(run_id))[cash.ref].value == "$214,000"
    assert (await stores.evidence.get_many(run_id, [cash.ref]))[cash.ref].value == "$214,000"
    # A new ref in the same call is still recorded.
    goal = make_evidence("profile:goal:GOAL-1", "Retire at 62")
    await stores.evidence.add(run_id, [newer, goal])
    assert await stores.evidence.refs(run_id) == {cash.ref, risk.ref, goal.ref}


async def check_ask_answers(stores: Stores, prefix: str) -> None:
    thread = f"{prefix}-thread"
    first = make_answer(f"{prefix}-a1", thread, minutes=0)
    await stores.ask_answers.save(make_answer(f"{prefix}-a2", thread, minutes=1))
    await stores.ask_answers.save(first)
    assert await stores.ask_answers.get(first.answer_id) == first
    assert await stores.ask_answers.get(f"{prefix}-nope") is None
    assert [a.answer_id for a in await stores.ask_answers.list_thread(thread)] == [f"{prefix}-a1", f"{prefix}-a2"]


async def check_audit(stores: Stores, prefix: str) -> None:
    run_id, plan_id = f"{prefix}-run", f"PLAN-{prefix}-1"
    before = await stores.audit.count()
    first = await stores.audit.append(make_event(run_id, "run.started", plan_id=plan_id))
    second = await stores.audit.append(
        make_event(run_id, "tool.result", plan_id=plan_id, duration_ms=12, payload={"evidence_refs": ["a:b:c"]})
    )
    third = await stores.audit.append(
        make_event(run_id, "model.called", tokens_in=100, tokens_out=20, cost_usd=0.0004, user_id="supervisor-1")
    )
    await stores.audit.append(make_event(f"{prefix}-other-run", "run.started"))

    assert first.event_id < second.event_id < third.event_id
    assert first.ts is not None and first.ts.tzinfo is not None
    assert second.duration_ms == 12 and second.payload == {"evidence_refs": ["a:b:c"]}
    assert (third.tokens_in, third.tokens_out, third.cost_usd) == (100, 20, 0.0004)
    assert (first.user_id, third.user_id) == (None, "supervisor-1")  # the person a row belongs to

    assert await stores.audit.for_run(run_id) == [first, second, third]
    assert await stores.audit.for_run(run_id, after_event_id=first.event_id) == [second, third]
    assert await stores.audit.for_plan(plan_id) == [first, second]
    recent = await stores.audit.recent(limit=2)
    assert len(recent) == 2 and recent[0].event_id > recent[1].event_id
    assert await stores.audit.count() == before + 4
    assert await stores.audit.count(kind="model.called") >= 1

    # A search runs over the whole log, before the limit, so an old row is found however many came after.
    person = f"user:{prefix}-maya"
    reads = f"{prefix}-screen-reads"
    decided = await stores.audit.append(
        make_event(run_id, "approval.recorded", plan_id=plan_id, actor=person, household_id=f"HH-{prefix}")
    )
    for _ in range(6):
        await stores.audit.append(make_event(reads, "tool.called", actor=person))
    by_person = await stores.audit.search(actor=person, limit=3)
    assert len(by_person) == 3 and {e.kind for e in by_person} == {"tool.called"}
    assert by_person[0].event_id > by_person[1].event_id  # newest first
    assert await stores.audit.search(actor=person, kind="approval.recorded", limit=3) == [decided]
    assert await stores.audit.search(household_id=f"HH-{prefix}") == [decided]
    assert [e.event_id for e in await stores.audit.search(plan_id=plan_id)] == [
        decided.event_id,
        second.event_id,
        first.event_id,
    ]
    assert await stores.audit.search(kind="no.such.kind") == []
    # The rows that only record a screen being read can be left out, and only those.
    without = await stores.audit.search(actor=person, hide_run_id=reads, hide_actor_prefix="user:")
    assert without == [decided]
    kept = await stores.audit.search(plan_id=plan_id, hide_run_id=run_id, hide_actor_prefix="user:")
    assert [e.event_id for e in kept] == [second.event_id, first.event_id]  # the person's row of that run is hidden
    actors, kinds = await stores.audit.actors_and_kinds()
    assert {person, "agent:planner"} <= set(actors) and actors == sorted(set(actors))
    assert {"approval.recorded", "model.called", "run.started", "tool.called", "tool.result"} <= set(kinds)
    assert kinds == sorted(set(kinds))


ALL_CHECKS = (check_plans, check_runs, check_insights, check_approvals, check_evidence, check_ask_answers, check_audit)
