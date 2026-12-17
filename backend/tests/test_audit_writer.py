"""The audit writer gives every event kind in the contract a plain-English title."""

from __future__ import annotations

import pytest

from fullbook.domain.runtime import RunContext
from fullbook.governance.audit import EVENT_KINDS, AuditWriter, title_for
from fullbook.stores import memory_stores

CONTRACT_KINDS = [
    "run.started",
    "step.started",
    "tool.called",
    "tool.result",
    "tool.denied",
    "model.called",
    "model.denied",
    "recommendation.proposed",
    "recommendation.denied",
    "recommendation.accepted",
    "finding.added",
    "question.added",
    "statement.dropped",
    "checker.verdict",
    "plan.routed",
    "draft.created",
    "approval.requested",
    "review.opened",
    "edit.denied",
    "approval.denied",
    "approval.recorded",
    "draft.released",
    "run.completed",
    "run.failed",
    "insight.created",
    "ask.answered",
]


def test_every_contract_kind_has_a_title_and_no_other_kind_exists():
    assert sorted(EVENT_KINDS) == sorted(CONTRACT_KINDS)
    for kind in CONTRACT_KINDS:
        assert title_for(kind, {})  # a missing payload never fails a write


@pytest.mark.parametrize(
    ("kind", "payload", "title"),
    [
        ("run.started", {"kind": "plan", "household_name": "The Adeyemi-Clarke household"},
         "Started a plan run for The Adeyemi-Clarke household"),
        ("step.started", {"step": "gather"}, "Reading the household's records"),
        ("tool.result", {"tool": "banking.get_accounts", "evidence_refs": ["a", "b"]},
         "banking.get_accounts returned 2 evidence records"),
        ("model.called", {"role": "planner", "turn": 3}, "The planner model replied (turn 3)"),
        ("recommendation.proposed", {"title": "Invest $180,000 in Balanced Growth"},
         "Proposed: Invest $180,000 in Balanced Growth"),
        ("recommendation.proposed", {"kind": "invest_cash", "amount": 180000, "portfolio_id": "MP-BAL"},
         "Proposed: invest cash of $180,000 in MP-BAL"),
        ("recommendation.denied", {"rule_id": "R3-cash-floor", "message": "The floor is $106,800."},
         "Refused by R3-cash-floor: The floor is $106,800."),
        ("checker.verdict", {"statements_checked": 14, "statements_dropped": 1},
         "Checker reviewed 14 statements and dropped 1"),
        ("plan.routed", {"lane": "full_review"}, "Routed to full review"),
        ("draft.created", {"kind": "meeting_invite"}, "Created the meeting invitation draft"),
        ("review.opened", {"user_name": "Maya Okafor"}, "Maya Okafor opened the plan"),
        ("approval.recorded",
         {"decision": "approved", "approver_name": "Maya Okafor", "review_seconds": 95, "edits": 1},
         "Maya Okafor approved the plan with 1 edit after 95 seconds of review"),
        ("approval.denied", {"user_name": "Maya Okafor", "rule_id": "R8-full-review-approver",
                             "message": "Only a supervisor may approve it."},
         "Approval by Maya Okafor refused by R8-full-review-approver: Only a supervisor may approve it."),
        ("approval.denied", {"user_name": "Maya Okafor", "message": "This plan has changed since it was opened."},
         "Approval by Maya Okafor refused: This plan has changed since it was opened."),
        ("approval.recorded",
         {"decision": "approved", "approver_name": "Maya Okafor", "review_seconds": 95, "edits": 1,
          "removed_after_edit": [{"text": "one"}, {"text": "two"}]},
         "Maya Okafor approved the plan with 1 edit after 95 seconds of review. "
         "2 sentences written before the edit were removed"),
        ("edit.denied", {"user_name": "Maya Okafor", "rule_id": "R3-cash-floor", "message": "The floor is $106,800."},
         "Maya Okafor's edit refused by R3-cash-floor: The floor is $106,800."),
        ("edit.denied", {"rule_id": "R3-cash-floor", "message": "The floor is $106,800."},
         "Edit refused by R3-cash-floor: The floor is $106,800."),
        ("approval.requested", {"lane": "fast", "status": "ready"}, "Waiting for an advisor to review"),
        ("approval.requested", {"lane": "data_request", "status": "needs_data"},
         "Kept for the advisor to read. The plan is a data request and cannot be approved"),
        ("approval.requested", {"lane": "hold", "status": "held"},
         "Kept for the advisor to read. The plan is on hold and cannot be approved"),
        ("step.started", {"step": "await_approval", "status": "ready"}, "Waiting for the advisor"),
        ("step.started", {"step": "await_approval", "status": "held"}, "Keeping the plan for the advisor to read"),
        ("draft.released", {"kind": "plan"}, "Released the plan draft to the advisor"),
        ("tool.called", {"tool": "banking.get_accounts"}, "Called banking.get_accounts"),
        ("tool.called", {"tool": "plan.add_finding", "unchecked_model_text": True},
         "Called plan.add_finding with text the model wrote, not yet checked"),
        ("tool.denied", {"tool": "plan.finish", "unchecked_model_text": True, "message": "The budget is spent."},
         "Refused plan.finish, which carried text the model wrote, not yet checked: The budget is spent."),
        ("finding.added", {"text": "Cash is $214,000."}, "Finding the model wrote, not yet checked: Cash is $214,000."),
        ("question.added", {"text": "Is the tuition one payment?"},
         "Open question the model wrote, not yet checked: Is the tuition one payment?"),
        ("ask.answered", {"question": "What is the cash position?"}, "Answered: What is the cash position?"),
    ],
)  # fmt: skip
def test_titles(kind, payload, title):
    assert title_for(kind, payload) == title


async def test_the_writer_fills_in_the_run_and_refuses_unknown_kinds():
    stores = memory_stores()
    writer = AuditWriter(stores.audit)
    run = RunContext(run_id="run-1", plan_id="PLAN-0007-1", household_id="HH-0007")
    event = await writer.write("plan.routed", run, "system:policy", {"lane": "fast"}, duration_ms=3)
    assert (event.event_id, event.run_id, event.plan_id, event.household_id) == (1, "run-1", "PLAN-0007-1", "HH-0007")
    assert event.title == "Routed to the fast lane" and event.duration_ms == 3
    custom = await writer.write("run.completed", run, "user:advisor-1", title="Done by hand")
    assert custom.title == "Done by hand"
    with pytest.raises(ValueError, match="unknown audit event kind"):
        await writer.write("trade.placed", run, "agent:planner")
    assert await stores.audit.count() == 2


async def test_a_title_does_not_get_an_unknown_kind_into_the_log():
    """The set of kinds is closed. Passing a title does not skip the check."""
    stores = memory_stores()
    writer = AuditWriter(stores.audit)
    run = RunContext(run_id="run-1")
    with pytest.raises(ValueError, match="unknown audit event kind"):
        await writer.write("totally.made.up", run, "anyone:at-all", title="Looks official")
    assert await stores.audit.count() == 0


async def test_every_row_names_the_person_the_work_belongs_to():
    stores = memory_stores()
    writer = AuditWriter(stores.audit)
    by_a_person = RunContext(run_id="run-1", plan_id="PLAN-0007-1", user_id="supervisor-1")
    by_nobody = RunContext(run_id="run-2")
    assert (await writer.write("tool.called", by_a_person, "system:policy", {"tool": "t"})).user_id == "supervisor-1"
    assert (await writer.write("tool.called", by_nobody, "agent:insight", {"tool": "t"})).user_id is None


@pytest.mark.parametrize("kind", ["finding.added", "question.added"])
async def test_a_row_of_unchecked_model_text_is_always_marked_and_a_title_cannot_hide_it(kind):
    stores = memory_stores()
    writer = AuditWriter(stores.audit)
    run = RunContext(run_id="run-1")

    event = await writer.write(kind, run, "agent:planner", {"text": "Cash is $214,000."}, title="Cash is $214,000.")

    assert event.payload["unchecked_model_text"] is True
    assert "not yet checked" in event.title and event.title != "Cash is $214,000."
    # A tool row is marked by its caller. Marked, it too keeps the standard title.
    called = await writer.write(
        "tool.called", run, "agent:planner", {"tool": "plan.finish", "unchecked_model_text": True}, title="Finished"
    )
    assert called.title == "Called plan.finish with text the model wrote, not yet checked"
