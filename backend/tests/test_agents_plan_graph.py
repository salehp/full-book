"""The plan graph, end to end: scripted model, real gateways in memory, real policy."""

from __future__ import annotations

import json

import pytest
from langchain_core.messages import AIMessage, ToolMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langgraph.types import Command

from fullbook.agents import plan_graph
from fullbook.domain.errors import ToolCallError
from fullbook.domain.gateway_types import Draft
from fullbook.domain.models import Lane, PlanStatus, RuleOutcome
from fullbook.governance.approvals import validate_edits
from fullbook.governance.evidence import plan_statements
from fullbook.model import scripted
from fullbook.model.factory import get_chat_model
from fullbook.model.schemas import CheckerReport, StatementVerdict
from fullbook.model.scripted import ScriptedChatModel
from fullbook.tools.executor import ToolDenied
from fullbook.tools.transport import Caller, InMemoryConnector

from .conftest import SIGNING_KEY
from .factories import forged_token
from .test_agents_support import (
    ADVISOR,
    SUPERVISOR,
    FailOnce,
    amount_edit,
    approval,
    context,
    count,
    gateway_servers,
    real_agents,
    rejection,
    shown,
    supervisor_approval,
)

NODES = ["gather", "plan", "check", "route", "draft", "await_approval", "release"]


@pytest.fixture
def agents(tmp_path):
    return real_agents(tmp_path)


async def events_of(agents, plan):
    return await agents.runtime.stores.audit.for_run(plan.run_id)


async def draft_of(agents, draft_id: str) -> Draft:
    return await agents.book.draft(draft_id)


def config(plan):
    return {"configurable": {"thread_id": plan.run_id}}


# ---- the graph ---------------------------------------------------------------


def test_the_graph_has_exactly_the_seven_nodes_of_the_contract(agents):
    assert [n for n in agents.plans.graph.get_graph().nodes if not n.startswith("__")] == NODES


# ---- HH-0007: the live-demo household -----------------------------------------


async def test_hh0007_is_refused_once_replans_and_stops_at_the_advisor(agents):
    plan = await agents.plans.prepare("HH-0007")

    assert (plan.status, plan.lane) == (PlanStatus.ready, Lane.fast)
    assert plan.household_name == "The Adeyemi-Clarke household"
    assert plan.model.scripted

    # First proposal refused by the cash floor, second accepted.
    invest = plan.recommendations[0]
    assert (invest.kind, invest.amount, invest.portfolio_id) == ("invest_cash", 105_000, "MP-BAL")
    assert invest.title == "Invest $105,000 in Balanced Growth"
    (refusal,) = invest.denied_attempts
    assert refusal.rule_id == "R3-cash-floor"
    assert refusal.facts["amount"] == 180_000
    assert refusal.facts["cash_floor"] == 106_800
    assert refusal.max_allowed == 107_200
    assert all(r.outcome == RuleOutcome.allow for r in invest.rule_results)
    assert [r.kind for r in plan.recommendations] == ["invest_cash", "reinvest_maturing_cd", "consolidate_held_away"]
    # Every title and the headline are built in code from what the policy checked.
    assert [r.title for r in plan.recommendations] == [
        "Invest $105,000 in Balanced Growth",
        "Reinvest the maturing $85,000 deposit in Balanced Growth",
        "Discuss bringing the money held at Larkspur Securities to the bank",
    ]
    assert plan.headline == "Invest $105,000 in Balanced Growth; reinvest a maturing $85,000 deposit"

    # The chart is for the accepted amount, not the refused one.
    assert plan.projection and plan.projection.inputs.invest_amount == 105_000

    # Money held elsewhere is on the balance sheet, marked as inferred.
    assert plan.balance_sheet and plan.balance_sheet.liquid_cash == 214_000
    held = [line for line in plan.balance_sheet.lines if line.inferred]
    assert len(held) == 1 and "Larkspur Securities" in held[0].label and held[0].amount == 60_000

    # Every statement the advisor sees cites a record this run read.
    registry = await agents.runtime.stores.evidence.refs(plan.run_id)
    statements = plan_statements(plan)
    assert statements and all(s.refs and set(s.refs) <= registry for s in statements)
    assert plan.checker and plan.checker.passed and plan.checker.statements_checked == len(statements)
    assert plan.dropped_statements == [] and plan.checker.statements_unconfirmed == 0

    events = await events_of(agents, plan)
    steps = [e.payload["step"] for e in events if e.kind == "step.started"]
    assert steps == ["gather", "plan", "check", "route", "draft", "await_approval"]
    assert events[0].kind == "run.started" and events[-1].kind == "approval.requested"
    assert count(events, "recommendation.denied") == 1
    assert count(events, "recommendation.accepted") == 3
    assert all(e.plan_id == plan.plan_id for e in events)

    planner_turns = [e for e in events if e.kind == "model.called" and e.payload["role"] == "planner"]
    assert 1 <= len(planner_turns) <= plan_graph.nodes.MAX_PLANNER_TURNS
    assert [e.payload["turn"] for e in planner_turns] == list(range(1, len(planner_turns) + 1))
    assert all(e.duration_ms is not None for e in planner_turns)
    assert count([e for e in events if e.payload.get("role") == "checker"], "model.called") == 1

    # It is waiting. Nothing has been released.
    run = await agents.runtime.stores.runs.get(plan.run_id)
    assert run.status == "waiting_approval" and run.mode == "scripted"
    assert (await agents.plans.graph.aget_state(config(plan))).next == ("await_approval",)
    assert count(events, "draft.released") == 0
    for draft_id, kind in ((plan.draft_id, "plan"), (plan.invite_draft_id, "meeting_invite")):
        draft = await draft_of(agents, draft_id)
        assert (draft.kind, draft.status, draft.version) == (kind, "draft", 1)
    assert "Invest $105,000 in Balanced Growth" in (await draft_of(agents, plan.draft_id)).body_markdown


async def test_approving_hh0007_releases_once_however_often_the_graph_is_resumed(agents):
    stores = agents.runtime.stores
    plan = await agents.plans.prepare("HH-0007")

    outcome = await agents.plans.decide(plan.plan_id, approval(plan))

    assert outcome.status == "released"
    released = outcome.plan
    assert released.status == PlanStatus.released and released.version == 1
    assert released.approval.decision == "approved" and released.approval.approver.user_id == "advisor-1"
    # The drafts gateway verified the token itself before it released each draft.
    for draft_id in (released.draft_id, released.invite_draft_id):
        draft = await draft_of(agents, draft_id)
        assert (draft.status, draft.released_by) == ("released", "advisor-1")

    events = await events_of(agents, plan)
    assert count(events, "approval.recorded") == 1
    assert count(events, "draft.released") == 2
    assert count(events, "run.completed") == 1
    assert events[-1].kind == "run.completed"
    assert len(await stores.approvals.list_approvals()) == 1
    assert (await stores.runs.get(plan.run_id)).status == "completed"
    rows = await stores.audit.count()

    # A second approval, a rejection, and a raw resume of the graph all change nothing.
    assert (await agents.plans.decide(plan.plan_id, approval(plan))).status == "not_waiting"
    assert (await agents.plans.decide(plan.plan_id, rejection())).status == "not_waiting"
    await agents.plans.graph.ainvoke(Command(resume=approval(plan).model_dump(mode="json")), config(plan))

    assert await stores.audit.count() == rows
    assert len(await stores.approvals.list_approvals()) == 1
    assert (await stores.plans.get(plan.plan_id)).status == PlanStatus.released


async def test_a_release_that_stops_half_way_finishes_later_with_no_duplicate_rows(tmp_path):
    # The second release call fails once: the plan document is out, the invitation is not.
    flaky = FailOnce(InMemoryConnector(gateway_servers(tmp_path)), "drafts.release_draft", on_call=2)
    agents = real_agents(tmp_path, flaky)
    stores = agents.runtime.stores
    plan = await agents.plans.prepare("HH-0007")

    with pytest.raises(ToolCallError):
        await agents.plans.decide(plan.plan_id, approval(plan))
    half = await stores.plans.get(plan.plan_id)
    assert half.status == PlanStatus.approved
    assert (await draft_of(agents, half.draft_id)).status == "released"
    assert (await draft_of(agents, half.invite_draft_id)).status == "draft"

    # The next attempt carries on with the approval already stored, whatever it is given.
    outcome = await agents.plans.decide(plan.plan_id, rejection())

    assert outcome.status == "released" and outcome.plan.approval.decision == "approved"
    assert (await draft_of(agents, half.invite_draft_id)).status == "released"
    events = await events_of(agents, plan)
    assert count(events, "approval.recorded") == 1
    assert count(events, "draft.released") == 2
    assert len({e.payload["draft_id"] for e in events if e.kind == "draft.released"}) == 2
    assert count(events, "run.completed") == 1
    assert len(await stores.approvals.list_approvals()) == 1


async def test_an_advisor_edit_to_150000_is_refused_by_r3_at_validate_and_at_approve(agents):
    stores = agents.runtime.stores
    plan = await agents.plans.prepare("HH-0007")
    too_much = amount_edit(150_000)

    # At validate: the same decide() that judged the planner, reading the records again.
    check = await validate_edits(plan, [too_much], agents.runtime.tools.policy_context(context(plan)))
    (denial,) = [r for r in check.response.results if r.outcome == RuleOutcome.deny]
    assert not check.allowed
    assert (denial.rule_id, denial.max_allowed) == ("R3-cash-floor", 107_200)

    # At approve: the graph refuses, records it, and goes back to waiting.
    outcome = await agents.plans.decide(plan.plan_id, approval(plan, too_much))

    assert outcome.status == "edits_refused"
    assert [r.rule_id for r in outcome.refusal.results if r.outcome == RuleOutcome.deny] == ["R3-cash-floor"]
    still = await stores.plans.get(plan.plan_id)
    assert (still.status, still.version, still.recommendations[0].amount) == (PlanStatus.ready, 1, 105_000)
    assert await stores.approvals.get_for_plan(plan.plan_id) is None
    events = await events_of(agents, plan)
    assert count(events, "edit.denied") == 1 and count(events, "draft.released") == 0
    assert count(events, "approval.recorded") == 0
    assert (await agents.plans.graph.aget_state(config(plan))).next == ("await_approval",)

    # An edit with a value of the wrong type is not a decision either.
    bad = await agents.plans.decide(plan.plan_id, approval(plan, amount_edit("a lot")))  # type: ignore[arg-type]
    assert bad.status == "edits_invalid" and "number" in bad.error


async def test_an_allowed_edit_is_applied_and_the_edited_version_is_what_is_released(agents):
    plan = await agents.plans.prepare("HH-0007")

    outcome = await agents.plans.decide(plan.plan_id, approval(plan, amount_edit(100_000)))

    assert outcome.status == "released"
    edited = outcome.plan
    invest = edited.recommendations[0]
    assert (edited.version, invest.amount, invest.edited_by) == (2, 100_000, "advisor-1")
    assert invest.title == "Invest $100,000 in Balanced Growth"
    assert edited.headline.startswith("Invest $100,000 in Balanced Growth")
    assert edited.projection.inputs.invest_amount == 100_000
    assert edited.approval.version == 2 and len(edited.approval.edits) == 1
    # Sentences about the projection of $105,000 are not released with a plan for $100,000.
    # The edit removed them. The evidence check did not drop them, so they are kept apart
    # from the statements that check dropped, and the check's own result is unchanged.
    assert edited.removed_after_edit and edited.dropped_statements == []
    assert all(d.reason == plan_graph.EDITED_REASON for d in edited.removed_after_edit)
    assert (edited.checker.passed, edited.checker.statements_dropped) == (True, 0)
    assert not any(ref.startswith("planning:") for s in invest.rationale for ref in s.refs)

    # The released drafts are the ones written for version 2. The version 1 drafts stay drafts.
    assert edited.draft_id != plan.draft_id
    new, old = await draft_of(agents, edited.draft_id), await draft_of(agents, plan.draft_id)
    assert (new.status, new.version) == ("released", 2) and "Invest $100,000" in new.body_markdown
    assert (old.status, old.version) == ("draft", 1)
    events = await events_of(agents, plan)
    assert count(events, "draft.released") == 2 and count(events, "approval.recorded") == 1
    # The audit trail says what was removed on the approval row. No row calls it a dropped statement.
    assert count(events, "statement.dropped") == 0
    recorded = next(e for e in events if e.kind == "approval.recorded")
    assert [r["text"] for r in recorded.payload["removed_after_edit"]] == [
        d.statement.text for d in edited.removed_after_edit
    ]
    assert recorded.title.startswith("Maya Okafor approved the plan with 1 edit after 95 seconds of review. ")
    assert recorded.title.endswith(("written before the edit was removed", "written before the edit were removed"))
    # The released document names the person who edited, not a user id, and does not call itself a draft for review.
    assert "Edited by Maya Okafor, advisor, before approval." in new.body_markdown
    assert "advisor-1" not in new.body_markdown and "Draft for advisor review" not in new.body_markdown
    assert "Version 2. For the advisor, not for the customer." in new.body_markdown


async def test_a_plan_with_no_edit_has_nothing_removed_after_an_edit(agents):
    plan = await agents.plans.prepare("HH-0007")

    released = (await agents.plans.decide(plan.plan_id, approval(plan))).plan

    assert released.removed_after_edit == [] and released.dropped_statements == []
    recorded = next(e for e in await events_of(agents, plan) if e.kind == "approval.recorded")
    assert recorded.payload["removed_after_edit"] == []
    assert recorded.title == "Maya Okafor approved the plan after 95 seconds of review"
    # The sentence a person reads names the approver and the role they act in. No user id, no sign-in.
    (allowed_by,) = released.approval.rule_results
    assert allowed_by.message == "This plan is not in full review, so Maya Okafor, advisor, may approve it."


async def test_a_statement_the_evidence_check_dropped_stays_dropped_when_the_plan_is_edited(agents):
    """HH-0042: the dropped statement is the evidence check's. An edit adds nothing to that list."""
    plan = await agents.plans.prepare("HH-0042")
    (dropped,) = plan.dropped_statements
    invest = plan.recommendations[0]
    edit = amount_edit(invest.amount - 20_000, old=invest.amount)

    outcome = await agents.plans.decide(plan.plan_id, supervisor_approval(plan, edit))

    assert outcome.status == "released"
    assert outcome.plan.dropped_statements == [dropped]
    assert outcome.plan.removed_after_edit
    assert dropped.statement.statement_id not in {d.statement.statement_id for d in outcome.plan.removed_after_edit}
    events = await events_of(agents, plan)
    assert count(events, "statement.dropped") == 1  # the one the check step wrote, and no other
    (allowed_by,) = outcome.plan.approval.rule_results
    assert allowed_by.message == "This plan is in full review and Daniel Reyes is acting as supervisor."


@pytest.mark.parametrize(
    ("household_id", "lane", "firms"),
    [
        ("HH-0011", Lane.fast, [("Tidewater Retirement", 64_800), ("Quillmere Invest", 21_500)]),
        ("HH-0043", Lane.full_review, [("Larkspur Securities", 39_000), ("Tidewater Retirement", 28_800)]),
    ],
)
async def test_money_held_at_more_than_one_firm_names_each_firm_with_its_sum(agents, household_id, lane, firms):
    """The amount is the total over every firm, so no title or sentence may put it on one of them."""
    plan = await agents.plans.prepare(household_id)

    (held_away,) = [r for r in plan.recommendations if r.kind == "consolidate_held_away"]
    names = " and ".join(name for name, _ in firms)
    assert held_away.title == f"Discuss bringing the money held at {names} to the bank"
    assert held_away.amount == sum(amount for _, amount in firms)
    sentences = [s.text for s in held_away.rationale]
    for name, amount in firms:
        (sentence,) = [s for s in sentences if f"has gone to {name}" in s]
        assert sentence.endswith(f"${amount:,} in all.")
        # The monthly figure times the months is the sum the sentence states.
        monthly, months = sentence.split(" a month")[0], sentence.split(" for ")[1].split(" months")[0]
        assert int(monthly.strip("$").replace(",", "")) * int(months) == amount
    total = sentences[-1]
    assert total.startswith(
        f"Together that suggests about ${held_away.amount:,.0f} is held outside the bank, at {names}."
    )
    assert held_away.rationale[-1].inferred
    # Truthful text passes the evidence check, and the lane is what it was.
    assert plan.checker.passed and plan.dropped_statements == []
    assert plan.lane == lane
    held = {line.label: line.amount for line in plan.balance_sheet.lines if line.label.startswith("Held at")}
    assert held == {f"Held at {name} (estimate from payments)": amount for name, amount in firms}


async def test_a_plan_that_cannot_be_approved_does_not_say_it_waits_for_a_review(agents):
    titles = {}
    for household_id in ("HH-0019", "HH-0023", "HH-0007"):
        plan = await agents.plans.prepare(household_id)
        events = await events_of(agents, plan)
        titles[household_id] = [e.title for e in events if e.kind == "approval.requested"] + [
            e.title for e in events if e.kind == "step.started" and e.payload.get("step") == "await_approval"
        ]

    assert titles["HH-0019"] == [
        "Kept for the advisor to read. The plan is a data request and cannot be approved",
        "Keeping the plan for the advisor to read",
    ]
    assert titles["HH-0023"] == [
        "Kept for the advisor to read. The plan is on hold and cannot be approved",
        "Keeping the plan for the advisor to read",
    ]
    assert titles["HH-0007"] == ["Waiting for an advisor to review", "Waiting for the advisor"]


async def test_rejecting_marks_the_plan_rejected_and_releases_nothing(agents):
    plan = await agents.plans.prepare("HH-0007")

    outcome = await agents.plans.decide(plan.plan_id, rejection("The customer is moving abroad."))

    assert outcome.status == "rejected" and outcome.plan.status == PlanStatus.rejected
    assert outcome.plan.approval.reason == "The customer is moving abroad."
    events = await events_of(agents, plan)
    assert count(events, "draft.released") == 0
    assert count(events, "approval.recorded") == 1 and count(events, "run.completed") == 1
    assert (await draft_of(agents, plan.draft_id)).status == "draft"
    assert (await agents.plans.decide(plan.plan_id, approval(plan))).status == "not_waiting"


# ---- the release tool ----------------------------------------------------------


async def test_the_release_tool_refuses_without_a_token(tmp_path):
    servers = gateway_servers(tmp_path)
    agents = real_agents(tmp_path, InMemoryConnector(servers))
    plan = await agents.plans.prepare("HH-0007")
    tools, run = agents.runtime.tools, context(plan)

    # The app's own check (rule R5), in the tool executor.
    with pytest.raises(ToolDenied) as refused:
        await tools.as_actor("system:release").call("drafts.release_draft", {"draft_id": plan.draft_id}, run)
    assert refused.value.rule_id == "R5-approval-token"

    # A token for another plan is no better.
    other = forged_token(plan_id="PLAN-0042-1", version=1, draft_ids=[plan.draft_id], key=SIGNING_KEY)
    with pytest.raises(ToolDenied):
        await tools.as_actor("system:release").call(
            "drafts.release_draft", {"draft_id": plan.draft_id, "approval_token": other}, run
        )

    # No agent may call it at all (rule R6).
    with pytest.raises(ToolDenied) as out_of_scope:
        await tools.as_actor("agent:planner").call("drafts.release_draft", {"draft_id": plan.draft_id}, run)
    assert out_of_scope.value.rule_id == "R6-tool-scope"

    # And the drafts gateway refuses by itself, even when the app's check is skipped.
    direct = InMemoryConnector(servers)
    as_release = {"caller": Caller(actor="system:release", run_id=run.run_id), "timeout": 5}
    forged = forged_token(plan_id=plan.plan_id, version=1, draft_ids=[plan.draft_id], key="not-the-key")
    for token in ("", forged):
        with pytest.raises(ToolCallError, match="Release refused"):
            await direct.call(
                "drafts", "release_draft", {"draft_id": plan.draft_id, "approval_token": token}, **as_release
            )

    assert (await draft_of(agents, plan.draft_id)).status == "draft"
    assert count(await events_of(agents, plan), "tool.denied") == 3


# ---- the other hand-fixed households ---------------------------------------------


async def test_hh0019_has_a_stale_record_so_only_a_data_request_is_made(agents):
    plan = await agents.plans.prepare("HH-0019")

    assert (plan.lane, plan.status) == (Lane.data_request, PlanStatus.needs_data)
    (only,) = plan.recommendations
    assert only.kind == "request_data" and only.amount is None
    assert [d.rule_id for d in only.denied_attempts] == ["R1-record-fresh"]
    assert plan.projection is None

    # A data request cannot be approved for release.
    outcome = await agents.plans.decide(plan.plan_id, approval(plan))
    assert outcome.status == "blocked" and "request for updated details" in outcome.error
    assert count(await events_of(agents, plan), "draft.released") == 0


class GoesStraightToTheDataRequest(ScriptedChatModel):
    """A planner that reads the stale record and asks for data at once. It is never refused."""

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        cite = {"text": "The customer record was last reviewed on 2025-06-02.", "refs": ["profile:kyc:HH-0019"]}
        if any(isinstance(m, ToolMessage) for m in messages):
            call = ("finish", {"summary": [cite]})
        else:
            call = ("propose_recommendation", {"kind": "request_data", "rationale": [cite]})
        message = AIMessage(
            content="", tool_calls=[{"name": call[0], "args": call[1], "id": call[0], "type": "tool_call"}]
        )
        return ChatResult(generations=[ChatGeneration(message=message)])


async def test_the_data_request_lane_comes_from_the_record_not_from_what_the_model_tried(agents, monkeypatch):
    monkeypatch.setattr(
        plan_graph.nodes,
        "get_chat_model",
        lambda role, provider=None: (
            GoesStraightToTheDataRequest() if role == "planner" else get_chat_model(role, provider)
        ),
    )

    plan = await agents.plans.prepare("HH-0019")

    assert [r.kind for r in plan.recommendations] == ["request_data"]
    assert plan.recommendations[0].denied_attempts == []  # nothing was refused during planning
    assert (plan.lane, plan.status) == (Lane.data_request, PlanStatus.needs_data)


async def test_hh0023_opted_out_so_the_plan_is_held_and_no_invitation_is_drafted(agents):
    plan = await agents.plans.prepare("HH-0023")

    assert (plan.lane, plan.status) == (Lane.hold, PlanStatus.held)
    assert plan.recommendations and plan.draft_id
    assert plan.invite_draft_id is None

    events = await events_of(agents, plan)
    created = [e.payload["kind"] for e in events if e.kind == "draft.created"]
    assert created == ["plan"]
    # The tool gateway refused the invitation. The graph did not just skip it.
    (denied,) = [e for e in events if e.kind == "tool.denied"]
    assert denied.payload["tool"] == "drafts.create_meeting_invite_draft"
    assert denied.payload["rule_id"] == "R4-no-outreach-if-opted-out"

    assert (await agents.plans.decide(plan.plan_id, approval(plan))).status == "blocked"
    # The graph itself refuses, even when it is resumed without going through the runner.
    state = await agents.plans.graph.ainvoke(Command(resume=approval(plan).model_dump(mode="json")), config(plan))
    assert state["outcome"] == "blocked" and "opted out" in state["error"]
    assert (await agents.runtime.stores.plans.get(plan.plan_id)).status == PlanStatus.held
    assert count(await events_of(agents, plan), "draft.released") == 0
    assert (await draft_of(agents, plan.draft_id)).status == "draft"


async def test_hh0031_is_refused_twice_and_goes_to_full_review(agents):
    plan = await agents.plans.prepare("HH-0031")

    assert (plan.lane, plan.status) == (Lane.full_review, PlanStatus.ready)
    invest = plan.recommendations[0]
    assert [d.rule_id for d in invest.denied_attempts] == ["R2-shelf-and-suitability", "R3-cash-floor"]
    assert (invest.amount, invest.portfolio_id) == (95_000, "MP-CON")
    assert invest.amount <= invest.denied_attempts[1].max_allowed == 98_800
    assert any("2 proposals were refused" in reason for reason in plan.lane_reasons)

    # Rule R8: a plan in full review can be approved only by a supervisor. The advisor is refused,
    # with or without a note, and the refusal is in the audit log with the rule and the person.
    for attempt in (approval(plan), approval(plan, reason="I have read it and I am happy with it.")):
        refused = await agents.plans.decide(plan.plan_id, attempt)
        assert refused.status == "forbidden" and "Only a supervisor may approve it" in refused.error
        assert [r.rule_id for r in refused.refusal.results] == ["R8-full-review-approver"]
    stores = agents.runtime.stores
    still = await stores.plans.get(plan.plan_id)
    assert (still.status, still.approval) == (PlanStatus.ready, None)
    events = await events_of(agents, plan)
    denied = [e for e in events if e.kind == "approval.denied"]
    assert len(denied) == 2 and count(events, "draft.released") == 0 and count(events, "approval.recorded") == 0
    assert denied[0].payload["rule_id"] == "R8-full-review-approver" and denied[0].payload["user_role"] == "advisor"
    assert denied[0].user_id == "advisor-1" and denied[0].payload["rulebook_version"]

    # The supervisor needs a note of a few words. That is checked in code, not only on screen.
    no_note = await agents.plans.decide(plan.plan_id, supervisor_approval(plan, reason=None))
    assert no_note.status == "blocked" and "approval note" in no_note.error
    outcome = await agents.plans.decide(plan.plan_id, supervisor_approval(plan))
    assert outcome.status == "released"

    # The approver's id and role are on the approval, in the audit row and in the released draft.
    approved = outcome.plan.approval
    assert (approved.approver.user_id, approved.approver.role) == ("supervisor-1", "supervisor")
    assert [r.rule_id for r in approved.rule_results] == ["R8-full-review-approver"]
    assert approved.rulebook_version and approved.reviewed_version == 1
    recorded = next(e for e in await events_of(agents, plan) if e.kind == "approval.recorded")
    assert (recorded.actor, recorded.user_id) == ("user:supervisor-1", "supervisor-1")
    assert recorded.payload["approver_role"] == "supervisor" and recorded.payload["lane"] == "full_review"
    assert recorded.payload["rule_id"] == "R8-full-review-approver" and recorded.payload["rulebook_version"]
    assert (await draft_of(agents, outcome.plan.draft_id)).released_by == "supervisor-1"


async def test_hh0042_goes_to_full_review_because_of_the_size_of_the_amount(agents):
    plan = await agents.plans.prepare("HH-0042")

    assert (plan.lane, plan.status) == (Lane.full_review, PlanStatus.ready)
    invest = plan.recommendations[0]
    assert invest.amount > 250_000 and not invest.denied_attempts
    large = [r for r in invest.rule_results if r.rule_id == "R7-large-amount"]
    assert large and large[0].outcome == RuleOutcome.review
    assert any("above $250,000" in reason for reason in plan.lane_reasons)


async def test_hh0042_shows_the_checker_at_work_one_wrong_figure_is_dropped_by_code(agents):
    """The scripted planner writes one wrong figure for HH-0042, on purpose. The code check drops it."""
    plan = await agents.plans.prepare("HH-0042")

    (dropped,) = plan.dropped_statements
    assert dropped.statement.text == "The one-off on 2026-09-15 added $560,000 to the household's cash."
    assert dropped.reason == "quotes a figure that is not in the cited evidence: $560,000"
    # It cited a real record that the run read. Only the figure is wrong: the record says $540,000.
    registry = await agents.runtime.stores.evidence.all(plan.run_id)
    assert set(dropped.statement.refs) <= set(registry)
    assert "$540,000" in registry[dropped.statement.refs[0]].value

    # The plan did not pass the check clean, and the lane says so.
    assert (plan.checker.passed, plan.checker.statements_dropped, plan.checker.statements_unconfirmed) == (False, 1, 0)
    assert any("The evidence check dropped 1 statement" in reason for reason in plan.lane_reasons)
    assert "$560,000" not in {s.text for s in plan_statements(plan)}
    assert "$560,000" not in (await draft_of(agents, plan.draft_id)).body_markdown
    events = await events_of(agents, plan)
    (event,) = [e for e in events if e.kind == "statement.dropped"]
    assert event.actor == "system:policy" and "$560,000" in event.payload["text"]


@pytest.mark.parametrize("household_id", ["HH-0007", "HH-0019", "HH-0023", "HH-0031"])
async def test_the_deliberate_fault_is_in_one_household_only(agents, household_id):
    plan = await agents.plans.prepare(household_id)

    assert plan.dropped_statements == [] and plan.checker.passed


# ---- failure and evidence ---------------------------------------------------------


async def test_the_run_fails_cleanly_when_the_planner_runs_out_of_turns(agents, monkeypatch):
    monkeypatch.setattr(plan_graph.nodes, "MAX_PLANNER_TURNS", 3)

    plan = await agents.plans.prepare("HH-0007")

    assert plan.status == PlanStatus.failed
    assert plan.draft_id is None
    run = await agents.runtime.stores.runs.get(plan.run_id)
    assert run.status == "failed" and run.finished_at is not None
    events = await events_of(agents, plan)
    assert events[-1].kind == "run.failed"
    assert "did not finish within 3 model turns" in events[-1].payload["error"]
    assert count(events, "model.called") == 3
    assert count(events, "draft.created") == 0 and count(events, "approval.requested") == 0
    # A failed run is not waiting for anyone.
    assert (await agents.plans.decide(plan.plan_id, approval(plan))).status == "not_waiting"


STUMBLES = (
    ("list_transactions", {"limit": 5000}),
    ("read_every_customer", {}),
    ("project_plan", {"invest_amount": 1000, "portfolio_id": "MP-NOPE"}),
)
SHOWN_AFTER_A_STUMBLE: list = []  # what the model was sent on the turn after each stumble


class StumblesFirst(ScriptedChatModel):
    """A planner that gets things wrong before it follows the script.

    Turn 1: it answers in words and calls no tool. Turn 2: it sends arguments
    that do not fit, names a tool that does not exist, and asks the planning
    engine for a portfolio that does not exist. After that it is the scripted
    planner, which is shown the conversation without those two turns.
    """

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        mine = sum(isinstance(m, AIMessage) for m in messages)
        if mine == 0:
            message = AIMessage(content="Let me think about this household first.")
        elif mine == 1:
            SHOWN_AFTER_A_STUMBLE.append(messages[-1])
            message = AIMessage(
                content="",
                tool_calls=[
                    {"name": name, "args": dict(args), "id": f"bad_{i}", "type": "tool_call"}
                    for i, (name, args) in enumerate(STUMBLES)
                ],
            )
        else:
            if mine == 2:
                SHOWN_AFTER_A_STUMBLE.extend(messages[-len(STUMBLES) :])
            # After the system prompt and the brief come its own two turns and the replies to them:
            # the text, the nudge, the message with the three calls, and the three tool messages.
            skip = 2 + 2 + 1 + len(STUMBLES)
            return super()._generate([*messages[:2], *messages[skip:]], stop=stop, run_manager=run_manager, **kwargs)
        return ChatResult(generations=[ChatGeneration(message=message)])


async def test_a_planner_that_stumbles_is_told_what_went_wrong_and_the_run_carries_on(agents, monkeypatch):
    """Bad arguments, an unknown tool, a failed read and a reply with no tool call."""
    SHOWN_AFTER_A_STUMBLE.clear()
    monkeypatch.setattr(
        plan_graph.nodes,
        "get_chat_model",
        lambda role, provider=None: StumblesFirst() if role == "planner" else get_chat_model(role, provider),
    )

    plan = await agents.plans.prepare("HH-0007")

    # The run carried on to the same plan the script always builds.
    assert plan.status == PlanStatus.ready and plan.lane == Lane.fast
    assert plan.recommendations[0].amount == 105_000

    nudge, bad_arguments, no_such_tool, failed_read = SHOWN_AFTER_A_STUMBLE
    # A reply with no tool call is answered with a nudge, not treated as the end of the plan.
    assert nudge.type == "human" and nudge.content == plan_graph.nodes.NUDGE
    # Each failed call went back to the model as an error it can read. None of them stopped the run.
    assert all(isinstance(m, ToolMessage) and m.status == "error" for m in (bad_arguments, no_such_tool, failed_read))
    assert "The arguments for list_transactions are not valid" in json.loads(bad_arguments.content)["error"]
    assert "limit" in json.loads(bad_arguments.content)["error"]
    told = json.loads(no_such_tool.content)["error"]
    assert told.startswith("Refused by R6-tool-scope: agent:planner may not call read_every_customer.")
    assert "The tools are: list_portfolios, project_plan, list_transactions" in told
    assert "MP-NOPE" in json.loads(failed_read.content)["error"]

    # And each one is in the audit log for what it was.
    events = await events_of(agents, plan)
    failures = {
        e.payload["tool"]: e.payload["cause"] for e in events if e.kind == "tool.result" and not e.payload["ok"]
    }
    assert failures == {"banking.list_transactions": "invalid_arguments", "planning.project_plan": "tool"}
    (denied,) = [e for e in events if e.kind == "tool.denied"]
    assert denied.payload["tool"] == "read_every_customer" and denied.payload["rule_id"] == "R6-tool-scope"
    # The arguments that did not fit never reached a gateway: nothing was called for them.
    called = [e.payload for e in events if e.kind == "tool.called" and e.payload["tool"] == "banking.list_transactions"]
    assert all(payload["arguments"].get("limit") != 5000 for payload in called)


UNSUPPORTED_FINDINGS = [
    {"text": "The household owns a second home worth $900,000.", "refs": []},
    {"text": "A trust holds $2,000,000 for the children.", "refs": ["banking:account:ACC-99999"]},
    {"text": "Liquid cash is $999,000 across checking and savings.", "refs": ["banking:totals:HH-0007:liquid_cash"]},
]


class Embellishing(ScriptedChatModel):
    """The scripted planner, plus three findings that the evidence does not support."""

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        result = super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)
        message = result.generations[0].message
        if any(call["name"] == "add_finding" for call in message.tool_calls):
            message.tool_calls = [
                *message.tool_calls,
                *(
                    {"name": "add_finding", "args": args, "id": f"extra_{i}", "type": "tool_call"}
                    for i, args in enumerate(UNSUPPORTED_FINDINGS)
                ),
            ]
        return result


async def test_a_statement_the_evidence_does_not_support_never_reaches_the_advisor(agents, monkeypatch):
    monkeypatch.setattr(
        plan_graph.nodes,
        "get_chat_model",
        lambda role, provider=None: Embellishing() if role == "planner" else get_chat_model(role, provider),
    )

    plan = await agents.plans.prepare("HH-0007")

    reasons = {d.statement.text: d.reason for d in plan.dropped_statements}
    assert reasons["The household owns a second home worth $900,000."] == "no evidence cited"
    assert reasons["A trust holds $2,000,000 for the children."].startswith("cites a record this run never read")
    # The wrong figure cites a real record. Plain code catches it, before any model is asked.
    assert reasons["Liquid cash is $999,000 across checking and savings."] == (
        "quotes a figure that is not in the cited evidence: $999,000"
    )
    still_shown = {s.text for s in plan_statements(plan)}
    assert not still_shown & set(reasons)
    assert plan.checker.statements_dropped == 3 and not plan.checker.passed

    events = await events_of(agents, plan)
    dropped = [e for e in events if e.kind == "statement.dropped"]
    assert [e.actor for e in dropped] == ["system:policy", "system:policy", "system:policy"]
    document = (await draft_of(agents, plan.draft_id)).body_markdown
    assert "$900,000" not in document and "$2,000,000" not in document and "$999,000" not in document
    assert plan.status == PlanStatus.ready  # the rest of the plan still stands
    # A plan that did not pass the check clean is not a fast-lane plan.
    assert plan.lane == Lane.full_review
    assert any("The evidence check dropped 3 statements" in reason for reason in plan.lane_reasons)


async def test_a_second_run_makes_a_new_plan_and_the_older_one_can_no_longer_be_approved(agents):
    first = await agents.plans.prepare("HH-0007")
    second = await agents.plans.prepare("HH-0007")

    assert (first.plan_id, second.plan_id) == ("PLAN-0007-1", "PLAN-0007-2")
    assert first.draft_id != second.draft_id
    outcome = await agents.plans.decide(first.plan_id, approval(first))
    assert outcome.status == "blocked" and "PLAN-0007-2" in outcome.error
    assert (await agents.plans.decide(second.plan_id, approval(second))).status == "released"


# ---- the checker fails closed ---------------------------------------------------------


class StandInChecker:
    """Takes the place of the checker model in the check step. `verdicts` decides what it says."""

    def __init__(self, verdicts, on_call=None) -> None:
        self._verdicts = verdicts
        self._on_call = on_call
        self.statements: list[dict] = []

    async def ainvoke(self, messages):
        from fullbook.model.prompts import extract_json, text_of

        self.statements = extract_json(text_of(messages[-1]))["statements"]
        if self._on_call:
            await self._on_call()
        return {"raw": None, "parsed": self._verdicts(self.statements)}


def use_checker(monkeypatch, checker: StandInChecker) -> None:
    real = plan_graph.nodes.structured_model
    monkeypatch.setattr(
        plan_graph.nodes,
        "structured_model",
        lambda role, provider, schema: checker if role == "checker" else real(role, provider, schema),
    )


def confirm(statements: list[dict]) -> list[StatementVerdict]:
    return [StatementVerdict(statement_id=s["statement_id"], supported=True, reason="ok") for s in statements]


async def test_a_checker_that_says_nothing_confirms_nothing(agents, monkeypatch):
    checker = StandInChecker(lambda statements: CheckerReport(verdicts=[]))
    use_checker(monkeypatch, checker)

    plan = await agents.plans.prepare("HH-0007")

    # No verdict is not a yes. Every statement is treated as not confirmed and is removed.
    assert len(checker.statements) >= 8
    assert plan_statements(plan) == []
    assert len(plan.dropped_statements) == len(checker.statements)
    assert all("gave no verdict" in d.reason for d in plan.dropped_statements)
    verdict = plan.checker
    assert verdict.passed is False
    assert verdict.statements_dropped == verdict.statements_unconfirmed == len(checker.statements)
    assert not any("confirmed each one" in note for note in verdict.notes)
    # And the plan is not a fast-lane plan.
    assert (plan.lane, plan.status) == (Lane.full_review, PlanStatus.ready)
    assert any("the checker gave no verdict" in reason for reason in plan.lane_reasons)
    events = await events_of(agents, plan)
    assert count(events, "statement.dropped") == len(checker.statements)
    assert next(e for e in events if e.kind == "checker.verdict").payload["passed"] is False


async def test_a_statement_the_checker_skips_is_dropped_and_the_plan_goes_to_full_review(agents, monkeypatch):
    use_checker(monkeypatch, StandInChecker(lambda statements: CheckerReport(verdicts=confirm(statements[1:]))))

    plan = await agents.plans.prepare("HH-0007")

    (skipped,) = plan.dropped_statements
    assert "gave no verdict" in skipped.reason
    assert skipped.statement.statement_id not in {s.statement_id for s in plan_statements(plan)}
    assert (plan.checker.passed, plan.checker.statements_dropped, plan.checker.statements_unconfirmed) == (False, 1, 1)
    assert plan.lane == Lane.full_review
    # The advisor cannot approve it on the fast lane. It now needs the supervisor.
    assert (await agents.plans.decide(plan.plan_id, approval(plan))).status == "forbidden"


async def test_a_statement_the_checker_refuses_is_dropped_and_the_plan_goes_to_full_review(agents, monkeypatch):
    def refuse_first(statements):
        first = StatementVerdict(
            statement_id=statements[0]["statement_id"], supported=False, reason="the date is wrong"
        )
        return CheckerReport(verdicts=[first, *confirm(statements[1:])])

    use_checker(monkeypatch, StandInChecker(refuse_first))

    plan = await agents.plans.prepare("HH-0007")

    (refused,) = plan.dropped_statements
    assert refused.reason == "the checker could not confirm it: the date is wrong"
    assert (plan.checker.passed, plan.checker.statements_dropped, plan.checker.statements_unconfirmed) == (False, 1, 0)
    assert plan.lane == Lane.full_review
    dropped = [e for e in await events_of(agents, plan) if e.kind == "statement.dropped"]
    assert [e.actor for e in dropped] == ["agent:checker"]


async def test_a_checker_that_confirms_everything_leaves_the_plan_in_the_fast_lane(agents, monkeypatch):
    use_checker(monkeypatch, StandInChecker(lambda statements: CheckerReport(verdicts=confirm(statements))))

    plan = await agents.plans.prepare("HH-0007")

    assert plan.checker.passed and plan.dropped_statements == [] and plan.lane == Lane.fast


async def test_the_figure_check_runs_in_code_whatever_the_checker_model_says(agents, monkeypatch):
    """A checker model that confirms everything cannot save a wrong figure: code removed it first."""
    checker = StandInChecker(lambda statements: CheckerReport(verdicts=confirm(statements)))
    use_checker(monkeypatch, checker)

    plan = await agents.plans.prepare("HH-0042")

    assert [d.reason for d in plan.dropped_statements] == [
        "quotes a figure that is not in the cited evidence: $560,000"
    ]
    assert not any("$560,000" in s["text"] for s in checker.statements)  # the checker model never saw it
    assert plan.checker.passed is False


# ---- no unchecked text reaches the advisor ------------------------------------------------


async def test_no_sentence_is_in_the_plan_store_until_it_has_been_checked(agents, monkeypatch):
    stores = agents.runtime.stores
    seen_during_check: list[int] = []

    async def look_at_the_store():
        (stored,) = await stores.plans.list_plans(household_id="HH-0007")
        seen_during_check.append(len(plan_statements(stored)))
        # What code built from checked fields is already there.
        assert stored.recommendations[0].title == "Invest $105,000 in Balanced Growth"

    checker = StandInChecker(lambda statements: CheckerReport(verdicts=confirm(statements)), on_call=look_at_the_store)
    use_checker(monkeypatch, checker)

    plan = await agents.plans.prepare("HH-0007")

    assert seen_during_check == [0]  # a screen reading the plan during the check sees no sentence
    assert len(plan_statements(plan)) == len(checker.statements) >= 8  # after the check, the checked ones are there


async def test_a_run_that_fails_at_the_check_step_exposes_no_unchecked_sentence(agents, monkeypatch):
    use_checker(monkeypatch, StandInChecker(lambda statements: "this is not a verdict"))

    plan = await agents.plans.prepare("HH-0007")

    assert plan.status == PlanStatus.failed and plan.checker is None
    assert plan_statements(plan) == [] and plan.dropped_statements == []
    assert all(r.rationale == [] for r in plan.recommendations)
    events = await events_of(agents, plan)
    assert "did not return a verdict" in events[-1].payload["error"]
    assert plan.draft_id is None and count(events, "draft.created") == 0


def planner_rows(events) -> list:
    """The rows written before the check step began: everything the planner step left in the log."""
    check = next(i for i, e in enumerate(events) if e.kind == "step.started" and e.payload["step"] == "check")
    return events[:check]


def holds(event, sentences: set[str]) -> bool:
    """Whether a row carries one of the planner's sentences, in its title or anywhere in its payload."""
    row = json.dumps([event.title, event.payload])
    return any(json.dumps(sentence)[1:-1] in row for sentence in sentences)


@pytest.mark.parametrize("household_id", ["HH-0007", "HH-0042"])
async def test_every_audit_row_with_a_planner_sentence_is_marked_as_not_yet_checked(agents, household_id):
    """The audit log keeps what the model wrote. No such row may look checked."""
    plan = await agents.plans.prepare(household_id)
    sentences = {s.text for s in plan_statements(plan)} | {d.statement.text for d in plan.dropped_statements}
    assert len(sentences) >= 8
    rows = planner_rows(await events_of(agents, plan))

    carrying = [e for e in rows if holds(e, sentences)]
    assert {e.kind for e in carrying} == {"tool.called", "finding.added", "question.added"}
    for event in carrying:
        assert event.payload["unchecked_model_text"] is True, event.title
        assert "not yet checked" in event.title, event.title
    # Every sentence the planner wrote is in the record, and only rows that hold one are marked.
    assert all(any(holds(e, {sentence}) for e in carrying) for sentence in sentences)
    marked = [e for e in await events_of(agents, plan) if e.payload.get("unchecked_model_text")]
    assert [e.event_id for e in marked] == [e.event_id for e in carrying]
    assert {e.payload["tool"] for e in marked if e.kind == "tool.called"} == {
        "plan.propose_recommendation",
        "plan.add_finding",
        "plan.add_open_question",
        "plan.finish",
    }


async def test_the_wrong_figure_that_was_dropped_is_never_an_unmarked_row(agents):
    plan = await agents.plans.prepare("HH-0042")
    (dropped,) = plan.dropped_statements
    events = await events_of(agents, plan)

    before_the_drop = [e for e in events if e.kind != "statement.dropped" and holds(e, {dropped.statement.text})]
    assert len(before_the_drop) == 2  # the tool call that carried it, and the finding row
    assert all(e.payload["unchecked_model_text"] and "not yet checked" in e.title for e in before_the_drop)
    # The row that says what became of it names the same statement.
    (row,) = [e for e in events if e.kind == "statement.dropped"]
    assert row.payload["statement_id"] == dropped.statement.statement_id
    assert dropped.statement.statement_id in {e.payload.get("statement_id") for e in before_the_drop}


async def test_a_run_that_fails_at_the_check_step_leaves_only_marked_rows_for_what_the_planner_wrote(
    agents, tmp_path, monkeypatch
):
    # The same household prepared in another world, to learn the sentences the scripted planner writes.
    clean = await real_agents(tmp_path / "clean").plans.prepare("HH-0007")
    sentences = {s.text for s in plan_statements(clean)}
    use_checker(monkeypatch, StandInChecker(lambda statements: "this is not a verdict"))

    plan = await agents.plans.prepare("HH-0007")

    assert plan.status == PlanStatus.failed and plan_statements(plan) == []
    events = await events_of(agents, plan)
    assert count(events, "statement.dropped") == 0 and count(events, "checker.verdict") == 0
    carrying = [e for e in events if holds(e, sentences)]
    assert len(carrying) >= len(sentences)  # the log still holds what the model wrote
    for event in carrying:
        assert event.payload["unchecked_model_text"] is True, event.title
        assert "not yet checked" in event.title, event.title


class WritesItsOwnTitles(ScriptedChatModel):
    """The scripted planner, but it tries to send a title and a headline of its own that nothing supports.

    The tools have no such arguments. Each first try is refused as not valid,
    and the model then calls the tool as it is defined.
    """

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        result = super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)
        refused = {m.name for m in messages if isinstance(m, ToolMessage) and m.status == "error"}
        for call in result.generations[0].message.tool_calls:
            if call["name"] == "propose_recommendation" and "propose_recommendation" not in refused:
                call["args"]["title"] = "A guaranteed 40% return, approved by the regulator"
            if call["name"] == "finish" and "finish" not in refused:
                call["args"]["headline"] = "The customer has already agreed to all of this"
        return result


@pytest.mark.parametrize("household_id", ["HH-0007", "HH-0019"])
async def test_titles_and_the_headline_are_built_in_code_whatever_the_model_writes(agents, monkeypatch, household_id):
    monkeypatch.setattr(
        plan_graph.nodes,
        "get_chat_model",
        lambda role, provider=None: WritesItsOwnTitles() if role == "planner" else get_chat_model(role, provider),
    )

    plan = await agents.plans.prepare(household_id)

    expected = {
        "HH-0007": (
            "Invest $105,000 in Balanced Growth; reinvest a maturing $85,000 deposit",
            [
                "Invest $105,000 in Balanced Growth",
                "Reinvest the maturing $85,000 deposit in Balanced Growth",
                "Discuss bringing the money held at Larkspur Securities to the bank",
            ],
        ),
        "HH-0019": (
            "Customer record is out of date: ask for updated details before any advice",
            ["Ask the customer to confirm their details before any advice"],
        ),
    }[household_id]
    # The model's own title and headline were refused by the executor: the tools take no such argument.
    invalid = [
        e.payload["tool"]
        for e in await events_of(agents, plan)
        if e.kind == "tool.result" and e.payload.get("cause") == "invalid_arguments"
    ]
    assert set(invalid) == {"plan.propose_recommendation", "plan.finish"}
    assert (plan.headline, [r.title for r in plan.recommendations]) == expected
    everything = plan.model_dump_json() + (await draft_of(agents, plan.draft_id)).body_markdown
    everything += "".join(e.model_dump_json() for e in await events_of(agents, plan))
    assert "guaranteed" not in everything and "already agreed" not in everything


# ---- an edit cannot get round full review -------------------------------------------------


@pytest.fixture
def modest_hh0042(monkeypatch):
    """HH-0042 with a first proposal of $210,000 and no deliberate fault, so its plan is in the fast lane."""
    monkeypatch.setattr(scripted.planner, "FIRST_PROPOSAL_SHARE", 0.3)
    monkeypatch.setattr(scripted.planner, "DELIBERATE_FAULT_HOUSEHOLD", None)


async def test_an_edit_that_needs_full_review_cannot_be_approved_by_the_advisor(agents, modest_hh0042):
    stores = agents.runtime.stores
    plan = await agents.plans.prepare("HH-0042")
    assert (plan.lane, plan.recommendations[0].amount) == (Lane.fast, 210_000)
    raise_it = amount_edit(300_000, old=210_000)

    # The edit is within the cash floor, so the policy allows it. But $300,000 is above the
    # full-review threshold. The lane is worked out again after the edit, before anything is released.
    refused = await agents.plans.decide(plan.plan_id, approval(plan, raise_it, reason="Customer asked for more."))

    assert refused.status == "forbidden"
    assert refused.error.startswith("With these edits the plan needs a full review.")
    assert [r.rule_id for r in refused.refusal.results] == ["R8-full-review-approver"]
    still = await stores.plans.get(plan.plan_id)
    assert (still.status, still.version, still.lane, still.recommendations[0].amount) == (
        PlanStatus.ready,
        1,
        Lane.fast,
        210_000,
    )
    events = await events_of(agents, plan)
    assert count(events, "draft.released") == 0 and count(events, "approval.recorded") == 0
    assert count(events, "draft.created") == 2  # no draft was written for the refused version
    assert await stores.approvals.get_for_plan(plan.plan_id) is None
    assert (await draft_of(agents, plan.draft_id)).status == "draft"

    # The supervisor may approve the same edit, with a note.
    assert (
        await agents.plans.decide(plan.plan_id, supervisor_approval(plan, raise_it, reason=None))
    ).status == "blocked"
    outcome = await agents.plans.decide(plan.plan_id, supervisor_approval(plan, raise_it))
    assert outcome.status == "released"
    released = outcome.plan
    assert (released.version, released.lane, released.recommendations[0].amount) == (2, Lane.full_review, 300_000)
    assert released.headline == "Invest $300,000 in Long-Term Growth"
    assert any("above $250,000" in reason for reason in released.lane_reasons)
    assert "Invest $300,000 in Long-Term Growth" in (await draft_of(agents, released.draft_id)).body_markdown


async def test_an_edit_cannot_move_a_plan_out_of_full_review(agents, monkeypatch):
    monkeypatch.setattr(scripted.planner, "DELIBERATE_FAULT_HOUSEHOLD", None)
    plan = await agents.plans.prepare("HH-0042")
    assert plan.lane == Lane.full_review and plan.recommendations[0].amount == 580_000
    lower_it = amount_edit(200_000, old=580_000)

    # The advisor lowers the amount below the threshold and approves. It is still a full-review plan.
    refused = await agents.plans.decide(plan.plan_id, approval(plan, lower_it, reason="Lowered to stay in my lane."))
    assert refused.status == "forbidden"
    assert count(await events_of(agents, plan), "draft.released") == 0

    outcome = await agents.plans.decide(plan.plan_id, supervisor_approval(plan, lower_it))
    assert outcome.status == "released" and outcome.plan.lane == Lane.full_review
    assert plan_graph.EDIT_KEEPS_FULL_REVIEW in outcome.plan.lane_reasons


async def test_an_edit_of_a_deposit_or_a_held_away_amount_above_the_records_is_refused(agents):
    """A reinvestment of $9,000,000 for an $85,000 deposit is refused by rule R9, and nothing is released."""
    plan = await agents.plans.prepare("HH-0007")
    too_much = amount_edit(9_000_000, old=85_000, recommendation_id="REC-2")

    outcome = await agents.plans.decide(plan.plan_id, approval(plan, too_much))

    assert outcome.status == "edits_refused"
    (denial,) = [r for r in outcome.refusal.results if r.outcome == RuleOutcome.deny]
    assert (denial.rule_id, denial.max_allowed) == ("R9-amount-on-record", 85_000)
    held = amount_edit(9_999_999, old=60_000, recommendation_id="REC-3")
    assert (await agents.plans.decide(plan.plan_id, approval(plan, held))).status == "edits_refused"
    negative = amount_edit(-1, old=85_000, recommendation_id="REC-2")
    assert (await agents.plans.decide(plan.plan_id, approval(plan, negative))).status == "edits_refused"
    events = await events_of(agents, plan)
    assert count(events, "edit.denied") == 3 and count(events, "draft.released") == 0
    assert all(e.payload["rule_id"] == "R9-amount-on-record" for e in events if e.kind == "edit.denied")
    assert "$9,000,000" not in (await agents.runtime.stores.plans.get(plan.plan_id)).model_dump_json()


# ---- an approval is for what was on screen ---------------------------------------------------


async def test_an_approval_for_another_version_or_other_drafts_is_refused(agents):
    stores = agents.runtime.stores
    plan = await agents.plans.prepare("HH-0007")

    def approving(**reviewed):
        return plan_graph.AdvisorDecision(decision="approved", user=ADVISOR, **{**shown(plan), **reviewed})

    for decision, words in (
        (approving(plan_version=2), "Version 2 was reviewed and the plan is now at version 1"),
        (approving(draft_ids=[plan.draft_id, "DRF-not-this-one"]), "not the ones that were reviewed"),
        (approving(draft_ids=[plan.draft_id]), "not the ones that were reviewed"),
        (approving(plan_version=None), "does not say which plan version"),
        (approving(draft_ids=None), "does not say which plan version"),
    ):
        outcome = await agents.plans.decide(plan.plan_id, decision)
        assert outcome.status == "stale" and words in outcome.error, outcome.error

    still = await stores.plans.get(plan.plan_id)
    assert (still.status, still.approval) == (PlanStatus.ready, None)
    events = await events_of(agents, plan)
    denied = [e for e in events if e.kind == "approval.denied"]
    assert len(denied) == 5 and all(e.payload["reason"] == "stale" and e.user_id == "advisor-1" for e in denied)
    assert count(events, "draft.released") == 0

    # The same person, naming what is stored, is approved. The record says what was reviewed.
    outcome = await agents.plans.decide(plan.plan_id, approval(plan))
    assert outcome.status == "released"
    assert outcome.plan.approval.reviewed_version == 1
    assert outcome.plan.approval.reviewed_draft_ids == [plan.draft_id, plan.invite_draft_id]


class Changed:
    """A connector whose answer for one tool can be changed after the plan is prepared."""

    def __init__(self, inner, tool: str, change) -> None:
        self._inner, self._tool, self._change = inner, tool, change
        self.active = False

    async def call(self, domain, tool, arguments, **how):
        envelope = await self._inner.call(domain, tool, arguments, **how)
        if self.active and f"{domain}.{tool}" == self._tool:
            self._change(envelope.data)
        return envelope


async def test_the_policy_runs_again_on_every_recommendation_at_approval(tmp_path):
    """Nothing was edited, but the customer's cash fell while the plan waited. The plan is not released."""

    def cash_fell(accounts: dict) -> None:
        accounts["total_liquid_cash"] = 150_000  # it was $214,000 when the plan was prepared

    records = Changed(InMemoryConnector(gateway_servers(tmp_path)), "banking.get_accounts", cash_fell)
    agents = real_agents(tmp_path, records)
    stores = agents.runtime.stores
    plan = await agents.plans.prepare("HH-0007")
    assert plan.status == PlanStatus.ready
    records.active = True

    outcome = await agents.plans.decide(plan.plan_id, approval(plan))

    assert outcome.status == "records_changed"
    assert outcome.error.startswith("The customer's records have changed since this plan was prepared.")
    assert [r.rule_id for r in outcome.refusal.results if r.outcome == RuleOutcome.deny] == ["R3-cash-floor"]
    still = await stores.plans.get(plan.plan_id)
    assert (still.status, still.approval) == (PlanStatus.ready, None)
    events = await events_of(agents, plan)
    (denied,) = [e for e in events if e.kind == "approval.denied"]
    assert (denied.payload["reason"], denied.payload["rule_id"]) == ("records_changed", "R3-cash-floor")
    assert count(events, "draft.released") == 0 and count(events, "edit.denied") == 0

    # When the records are as they were, the same approval goes through.
    records.active = False
    assert (await agents.plans.decide(plan.plan_id, approval(plan))).status == "released"


async def test_a_customer_who_opted_out_while_the_plan_waited_gets_no_invitation(tmp_path):
    def opted_out(profile: dict) -> None:
        profile["consent"]["marketing_opt_out"] = True

    records = Changed(InMemoryConnector(gateway_servers(tmp_path)), "profile.get_profile", opted_out)
    agents = real_agents(tmp_path, records)
    plan = await agents.plans.prepare("HH-0007")
    assert plan.invite_draft_id
    records.active = True

    outcome = await agents.plans.decide(plan.plan_id, approval(plan))

    assert outcome.status == "records_changed" and "opted out" in outcome.error
    events = await events_of(agents, plan)
    (denied,) = [e for e in events if e.kind == "approval.denied"]
    assert denied.payload["rule_id"] == "R4-no-outreach-if-opted-out"
    assert count(events, "draft.released") == 0
    assert (await draft_of(agents, plan.invite_draft_id)).status == "draft"


@pytest.mark.parametrize("edits", [(), (amount_edit(100_000),)], ids=["no edit", "an allowed edit"])
async def test_a_customer_flagged_vulnerable_while_the_plan_waited_needs_the_supervisor(tmp_path, edits):
    """The lane is worked out again at approval, from the record as it is now, with or without edits."""

    def flagged(profile: dict) -> None:
        profile["vulnerable_flag"] = True

    records = Changed(InMemoryConnector(gateway_servers(tmp_path)), "profile.get_profile", flagged)
    agents = real_agents(tmp_path, records)
    stores = agents.runtime.stores
    plan = await agents.plans.prepare("HH-0007")
    assert (plan.status, plan.lane) == (PlanStatus.ready, Lane.fast)
    records.active = True

    # The advisor could approve this plan when it was prepared. Not any more.
    refused = await agents.plans.decide(plan.plan_id, approval(plan, *edits, reason="Looks right to me."))

    assert refused.status == "forbidden"
    assert [r.rule_id for r in refused.refusal.results] == ["R8-full-review-approver"]
    assert refused.error.startswith("The customer's records have changed since this plan was prepared.")
    assert "The customer is flagged as vulnerable." in refused.error
    still = await stores.plans.get(plan.plan_id)
    assert (still.status, still.version, still.approval) == (PlanStatus.ready, 1, None)
    events = await events_of(agents, plan)
    (denied,) = [e for e in events if e.kind == "approval.denied"]
    assert (denied.payload["reason"], denied.payload["rule_id"]) == ("forbidden", "R8-full-review-approver")
    assert count(events, "draft.released") == 0 and count(events, "approval.recorded") == 0
    assert await stores.approvals.get_for_plan(plan.plan_id) is None

    # The supervisor may approve it, and it is now a full-review plan: a note is needed.
    assert (await agents.plans.decide(plan.plan_id, supervisor_approval(plan, *edits, reason=None))).status == "blocked"
    outcome = await agents.plans.decide(plan.plan_id, supervisor_approval(plan, *edits))
    assert outcome.status == "released"
    assert outcome.plan.lane == Lane.full_review
    assert "The customer is flagged as vulnerable." in outcome.plan.lane_reasons
    assert outcome.plan.version == (2 if edits else 1)
    (recorded,) = [e for e in await events_of(agents, plan) if e.kind == "approval.recorded"]
    assert (recorded.payload["lane"], recorded.payload["approver_role"]) == ("full_review", "supervisor")


async def test_a_flag_that_was_lifted_while_the_plan_waited_does_not_move_it_out_of_full_review(tmp_path):
    def flagged(profile: dict) -> None:
        profile["vulnerable_flag"] = True

    records = Changed(InMemoryConnector(gateway_servers(tmp_path)), "profile.get_profile", flagged)
    records.active = True
    agents = real_agents(tmp_path, records)
    plan = await agents.plans.prepare("HH-0007")
    assert plan.lane == Lane.full_review and "The customer is flagged as vulnerable." in plan.lane_reasons
    records.active = False

    assert (await agents.plans.decide(plan.plan_id, approval(plan, reason="No longer flagged."))).status == "forbidden"
    outcome = await agents.plans.decide(plan.plan_id, supervisor_approval(plan))
    assert outcome.status == "released" and outcome.plan.lane == Lane.full_review


# ---- identity on the run ----------------------------------------------------------------------


async def test_every_audit_row_of_a_persons_action_names_that_person(agents):
    # A run nobody started, like the overnight job, names nobody.
    overnight = await agents.plans.prepare("HH-0023")
    assert {e.user_id for e in await events_of(agents, overnight)} == {None}

    # A run the advisor started names the advisor on every row: the planner's, the policy's, the tools'.
    plan = await agents.plans.prepare("HH-0007", started_by="advisor-1")
    prepared = await events_of(agents, plan)
    assert {e.user_id for e in prepared} == {"advisor-1"}
    assert {"agent:planner", "system:policy", "agent:checker", "system:release"} <= {e.actor for e in prepared}
    assert (await agents.runtime.stores.runs.get(plan.run_id)).started_by == "advisor-1"

    # The approval is the supervisor's action. Every row it writes names the supervisor.
    outcome = await agents.plans.decide(plan.plan_id, supervisor_approval(plan))
    assert outcome.status == "released"
    after = (await events_of(agents, plan))[len(prepared) :]
    assert {e.kind for e in after} >= {"tool.called", "approval.recorded", "draft.released", "run.completed"}
    assert {e.user_id for e in after} == {"supervisor-1"}
    assert SUPERVISOR.user_id == outcome.plan.approval.approver.user_id


# ---- the token the release step really uses ------------------------------------------------------


class Recording:
    """A connector that keeps the arguments of every call, to see the token the release step presents."""

    def __init__(self, inner) -> None:
        self._inner = inner
        self.calls: list[tuple[str, dict]] = []

    async def call(self, domain, tool, arguments, **how):
        self.calls.append((f"{domain}.{tool}", dict(arguments)))
        return await self._inner.call(domain, tool, arguments, **how)


async def test_the_release_token_comes_from_the_stored_approval_and_names_the_approver_and_role(tmp_path):
    import time

    from fullbook.governance.approvals import verify_approval_token

    recording = Recording(InMemoryConnector(gateway_servers(tmp_path)))
    agents = real_agents(tmp_path, recording)
    plan = await agents.plans.prepare("HH-0031")  # full review, so the supervisor approves

    started = time.time()
    outcome = await agents.plans.decide(plan.plan_id, supervisor_approval(plan))
    assert outcome.status == "released"

    tokens = {args["approval_token"] for tool, args in recording.calls if tool == "drafts.release_draft"}
    assert len(tokens) == 1  # one token for both drafts
    claims = verify_approval_token(tokens.pop(), SIGNING_KEY, plan_id=plan.plan_id, version=1)
    stored = await agents.runtime.stores.approvals.get_for_plan(plan.plan_id)
    assert (claims.approver, claims.approver_role, claims.approval_id) == (
        "supervisor-1",
        "supervisor",
        stored.approval_id,
    )
    assert sorted(claims.draft_ids) == sorted([plan.draft_id, plan.invite_draft_id])
    # The lifetime is the number in rule R5 of the rule file, not a constant in the code.
    lifetime = next(r for r in agents.runtime.tools.policy_context(context(plan)).rules.rules if r.id.startswith("R5"))
    assert started + lifetime.parameters.token_lifetime_seconds - 2 <= claims.exp <= time.time() + 600
    assert lifetime.parameters.token_lifetime_seconds == 600


# ---- the tool layer inside a plan run: budget, kill switch, run binding --------------------------


def settings_changed(monkeypatch, **values: str) -> None:
    from fullbook.config import get_settings

    for name, value in values.items():
        monkeypatch.setenv(name, value)
    get_settings.cache_clear()


async def test_every_tool_call_of_the_planner_model_goes_through_the_executor(agents):
    """No plan-building tool bypasses the executor. Each call leaves `tool.called` and `tool.result`."""
    plan = await agents.plans.prepare("HH-0007")
    events = await events_of(agents, plan)

    asked = [
        name
        for e in events
        if e.kind == "model.called" and e.actor == "agent:planner"
        for name in e.payload["tool_calls"]
    ]
    called = [e.payload["tool"] for e in events if e.kind == "tool.called" and e.actor == "agent:planner"]
    # Everything the model asked for is in the log as a tool call, in order, after the four reads of the gather step.
    assert [name.split(".", 1)[1] for name in called[4:]] == asked
    assert {"plan.propose_recommendation", "plan.add_finding", "plan.add_open_question", "plan.finish"} <= set(called)
    assert count(events, "tool.called") == count(events, "tool.result")
    proposals = sum(1 for name in called if name == "plan.propose_recommendation")
    assert proposals == count(events, "recommendation.proposed") == 4  # one refused, three accepted
    # The planner model was offered its fixed set and nothing else.
    assert not any("tools_offered" in e.payload for e in events if e.kind == "model.called")
    assert not any(name.startswith("catalogue.") for name in called)


async def test_a_plan_run_that_uses_up_its_model_calls_stops_and_says_why(agents, monkeypatch):
    settings_changed(monkeypatch, RUN_MAX_MODEL_CALLS="3")

    plan = await agents.plans.prepare("HH-0007")  # the scripted planner needs seven turns

    assert plan.status == PlanStatus.failed and plan.draft_id is None
    events = await events_of(agents, plan)
    assert count(events, "model.called") == 3
    (denied,) = [e for e in events if e.kind == "model.denied"]
    assert denied.actor == "agent:planner" and denied.payload["rule_id"] == "R10-run-budget"
    assert "budget of 3 model calls" in denied.payload["message"] and denied.payload["rulebook_version"]
    assert events[-1].kind == "run.failed" and "R10-run-budget" in events[-1].payload["error"]
    assert count(events, "draft.created") == 0 and plan_statements(plan) == []


async def test_a_plan_run_that_uses_up_its_tool_calls_stops_and_says_why(agents, monkeypatch):
    settings_changed(monkeypatch, RUN_MAX_TOOL_CALLS="6")

    plan = await agents.plans.prepare("HH-0007")

    assert plan.status == PlanStatus.failed and plan.draft_id is None
    events = await events_of(agents, plan)
    by_planner = [e for e in events if e.kind == "tool.called" and e.actor == "agent:planner"]
    assert len(by_planner) == 6
    denied = [e for e in events if e.kind == "tool.denied"]
    assert denied and denied[0].payload["rule_id"] == "R10-run-budget"
    # The refusal ends the run. The model is not handed the refusal to try something else.
    assert events[-1].kind == "run.failed" and "R10-run-budget" in events[-1].payload["error"]
    assert count(events, "model.called") <= 3


async def test_with_agent_tools_switched_off_no_plan_is_built_and_nothing_is_read(tmp_path, monkeypatch):
    from .conftest import Recording

    settings_changed(monkeypatch, AGENT_TOOLS_ENABLED="false")
    recording = Recording(InMemoryConnector(gateway_servers(tmp_path)))
    agents = real_agents(tmp_path, recording)

    plan = await agents.plans.prepare("HH-0007")

    assert plan.status == PlanStatus.failed
    assert recording.calls == []  # not one call reached a gateway
    events = await events_of(agents, plan)
    assert [e.kind for e in events] == ["run.started", "step.started", "tool.denied", "run.failed"]
    assert events[2].payload["rule_id"] == "R11-tools-switched-off"
    assert count(events, "model.called") == 0  # the model was never called either


class AsksAboutAnotherHousehold(ScriptedChatModel):
    """The scripted planner, but its transaction search names a household that is not the run's own."""

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        result = super()._generate(messages, stop=stop, run_manager=run_manager, **kwargs)
        for call in result.generations[0].message.tool_calls:
            if call["name"] == "list_transactions":
                call["args"]["household_id"] = "HH-0031"
        return result


async def test_the_planner_model_cannot_read_a_household_that_is_not_the_runs_own(tmp_path, monkeypatch):
    from .conftest import Recording

    monkeypatch.setattr(
        plan_graph.nodes,
        "get_chat_model",
        lambda role, provider=None: (
            AsksAboutAnotherHousehold() if role == "planner" else get_chat_model(role, provider)
        ),
    )
    recording = Recording(InMemoryConnector(gateway_servers(tmp_path)))
    agents = real_agents(tmp_path, recording)

    plan = await agents.plans.prepare("HH-0007")

    events = await events_of(agents, plan)
    (denied,) = [e for e in events if e.kind == "tool.denied"]
    assert denied.payload["tool"] == "banking.list_transactions" and denied.payload["rule_id"] == "R12-run-binding"
    assert denied.actor == "agent:planner"
    # Not one call for another household reached a gateway, and every caller token named HH-0007 or no household.
    assert {arguments.get("household_id", "HH-0007") for _, _, arguments in recording.calls} == {"HH-0007"}
    assert {caller.household_id for caller in recording.callers} <= {"HH-0007", None}
    assert {caller.run_id for caller in recording.callers} == {plan.run_id}
    # The refusal went back to the model as an error, and the plan was still built.
    assert plan.status == PlanStatus.ready and plan.recommendations


async def test_a_plan_run_stops_when_a_tool_it_needs_is_switched_off(agents, monkeypatch):
    """A model may not work round the kill switch. The run ends and says which rule ended it."""
    settings_changed(monkeypatch, DISABLED_TOOLS="planning.project_plan")

    plan = await agents.plans.prepare("HH-0007")

    assert plan.status == PlanStatus.failed and plan.draft_id is None
    events = await events_of(agents, plan)
    (denied,) = [e for e in events if e.kind == "tool.denied"]
    assert denied.payload["tool"] == "planning.project_plan" and denied.payload["rule_id"] == "R11-tools-switched-off"
    assert events[-1].kind == "run.failed" and "R11-tools-switched-off" in events[-1].payload["error"]
    assert count(events, "recommendation.proposed") == 0  # the model did not carry on without the projection


async def test_an_invitation_refused_by_any_rule_but_the_opt_out_rule_stops_the_run(agents, monkeypatch):
    """Only rule R4 means 'no invitation, hold the plan'. Any other refusal there is a fault, not a held plan."""
    settings_changed(monkeypatch, DISABLED_TOOLS="drafts.create_meeting_invite_draft")

    plan = await agents.plans.prepare("HH-0007")

    assert plan.status == PlanStatus.failed and plan.invite_draft_id is None
    events = await events_of(agents, plan)
    assert events[-1].kind == "run.failed" and "R11-tools-switched-off" in events[-1].payload["error"]
    assert count(events, "approval.requested") == 0  # the plan never reached an advisor as if it were whole


async def test_the_policy_reads_each_record_once_in_a_step_of_a_plan_run(agents):
    """Four proposals in the plan step, one read of each record, not one set of reads for each proposal."""
    plan = await agents.plans.prepare("HH-0007")
    events = await events_of(agents, plan)

    step = ""
    reads: dict[str, list[tuple[str, str]]] = {}
    for event in events:
        if event.kind == "step.started":
            step = event.payload["step"]
        elif event.kind == "tool.called" and event.actor == "system:policy":
            reads.setdefault(step, []).append(
                (event.payload["tool"], json.dumps(event.payload["arguments"], sort_keys=True))
            )
    assert count(events, "recommendation.proposed") == 4
    assert len(reads["plan"]) == len(set(reads["plan"])) == 4  # profile, accounts, cash flow, one portfolio
    assert all(len(calls) == len(set(calls)) for calls in reads.values())
    assert sum(len(calls) for calls in reads.values()) <= 6
    # Every one of those reads is still in the audit log, under the policy's own name.
    assert {tool for tool, _ in reads["plan"]} == {
        "profile.get_profile", "banking.get_accounts", "banking.get_cash_flow_summary", "products.get_portfolio",
    }  # fmt: skip
