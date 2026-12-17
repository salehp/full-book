"""The audit writer. It gives every event a plain-English title.

The titles are built from the payload keys noted beside each kind. A missing
key never fails a write; the title just says less.

Some rows hold sentences a model wrote before any check has read them: the
planner's findings and questions, and the arguments of its plan-building tool
calls. The log keeps them, because it is the record of what the model did. But
such a row must never look checked. Its payload carries `unchecked_model_text:
true` and its title says "not yet checked". A screen that shows the row must
show that too. Whether a sentence was later kept or dropped is in the
`statement.dropped` and `checker.verdict` rows that follow.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from fullbook.domain.models import AuditEvent
from fullbook.domain.runtime import NewAuditEvent, RunContext
from fullbook.domain.text import fmt_money
from fullbook.stores.protocols import AuditStore

STEP_TITLES = {
    "gather": "Reading the household's records",
    "plan": "Building the plan",
    "check": "Checking every statement against its evidence",
    "route": "Choosing the review lane",
    "draft": "Writing the drafts",
    "await_approval": "Waiting for the advisor",
    "release": "Releasing the approved drafts",
    "scan": "Scanning the book for signals",
    "answer": "Answering the question",
}

# The payload key that marks a row as holding model text no check has read.
UNCHECKED = "unchecked_model_text"
NOT_YET_CHECKED = "not yet checked"
# Kinds that always hold such text. The writer marks them itself, so a call
# site cannot forget. Tool rows are marked by the executor, from the tool's spec.
UNCHECKED_KINDS = ("finding.added", "question.added")

LANE_NAMES = {
    "fast": "the fast lane",
    "full_review": "full review",
    "data_request": "a data request",
    "hold": "hold",
}


def _short(text: Any, limit: int = 120) -> str:
    text = " ".join(str(text or "").split())
    return text if len(text) <= limit else text[: limit - 3].rstrip() + "..."


def _count(n: Any, noun: str) -> str:
    n = int(n or 0)
    return f"{n} {noun}" if n == 1 else f"{n} {noun}s"


def _tool_result(p: dict[str, Any]) -> str:
    if p.get("ok") is False:
        return f"{p.get('tool', 'A tool')} failed: {_short(p.get('error'))}"
    return f"{p.get('tool', 'A tool')} returned {_count(len(p.get('evidence_refs') or []), 'evidence record')}"


def _tool_called(p: dict[str, Any]) -> str:
    title = f"Called {p.get('tool', 'a tool')}"
    return f"{title} with text the model wrote, {NOT_YET_CHECKED}" if p.get(UNCHECKED) else title


def _tool_denied(p: dict[str, Any]) -> str:
    title = f"Refused {p.get('tool', 'a tool call')}"
    if p.get(UNCHECKED):
        title += f", which carried text the model wrote, {NOT_YET_CHECKED}"
    return f"{title}: {_short(p.get('message'))}"


def _proposed(p: dict[str, Any]) -> str:
    if p.get("title"):
        return f"Proposed: {_short(p['title'])}"
    text = f"Proposed: {str(p.get('kind', 'a recommendation')).replace('_', ' ')}"
    if p.get("amount") is not None:
        text += f" of {fmt_money(p['amount'])}"
    if p.get("portfolio_id"):
        text += f" in {p['portfolio_id']}"
    return text


def _approval_denied(p: dict[str, Any]) -> str:
    who = p.get("user_name") or "the advisor"
    by = f" by {p['rule_id']}" if p.get("rule_id") else ""
    return f"Approval by {who} refused{by}: {_short(p.get('message'))}"


def _approval(p: dict[str, Any]) -> str:
    who = p.get("approver_name") or "The advisor"
    verb = "rejected" if p.get("decision") == "rejected" else "approved"
    text = f"{who} {verb} the plan"
    if p.get("edits"):
        text += f" with {_count(p['edits'], 'edit')}"
    if p.get("review_seconds") is not None:
        text += f" after {p['review_seconds']} seconds of review"
    removed = len(p.get("removed_after_edit") or [])
    if removed:
        text += f". {_count(removed, 'sentence')} written before the edit {'was' if removed == 1 else 'were'} removed"
    return text


# A plan in one of these states is kept for the advisor to read. Nobody can approve it.
NOT_APPROVABLE = {"needs_data": "a data request", "held": "on hold"}


def _approval_requested(p: dict[str, Any]) -> str:
    kept = NOT_APPROVABLE.get(str(p.get("status")))
    if kept:
        return f"Kept for the advisor to read. The plan is {kept} and cannot be approved"
    return "Waiting for an advisor to review"


def _step(p: dict[str, Any]) -> str:
    step = str(p.get("step"))
    if step == "await_approval" and str(p.get("status")) in NOT_APPROVABLE:
        return "Keeping the plan for the advisor to read"
    return STEP_TITLES.get(step, f"Step: {p.get('step', 'unknown')}")


def _edit_denied(p: dict[str, Any]) -> str:
    """Names the person whose edit it was. The policy refused it, so the policy is the actor of the row."""
    whose = f"{p['user_name']}'s edit" if p.get("user_name") else "Edit"
    return f"{whose} refused by {p.get('rule_id', 'policy')}: {_short(p.get('message'))}"


def _verdict(p: dict[str, Any]) -> str:
    checked = _count(p.get("statements_checked"), "statement")
    dropped = int(p.get("statements_dropped") or 0)
    if dropped:
        return f"Checker reviewed {checked} and dropped {dropped}"
    return f"Checker reviewed {checked}; all are supported"


# kind -> title. The payload keys each title reads are in the lambda.
TITLES: dict[str, Callable[[dict[str, Any]], str]] = {
    "run.started": lambda p: (
        f"Started {'an' if str(p.get('kind', 'plan'))[:1] in 'aeio' else 'a'} "
        f"{p.get('kind', 'plan')} run" + (f" for {p['household_name']}" if p.get("household_name") else "")
    ),
    "step.started": _step,
    "tool.called": _tool_called,
    "tool.result": _tool_result,
    "tool.denied": _tool_denied,
    "model.called": lambda p: (
        f"The {p.get('role', 'agent')} model replied" + (f" (turn {p['turn']})" if p.get("turn") else "")
    ),
    "model.denied": lambda p: f"Refused a model call by {p.get('rule_id', 'policy')}: {_short(p.get('message'))}",
    "recommendation.proposed": _proposed,
    "recommendation.denied": lambda p: f"Refused by {p.get('rule_id', 'policy')}: {_short(p.get('message'))}",
    "recommendation.accepted": lambda p: f"Accepted: {_short(p.get('title') or 'the recommendation')}",
    "finding.added": lambda p: f"Finding the model wrote, {NOT_YET_CHECKED}: {_short(p.get('text'))}",
    "question.added": lambda p: f"Open question the model wrote, {NOT_YET_CHECKED}: {_short(p.get('text'))}",
    "statement.dropped": lambda p: f"Dropped a statement: {_short(p.get('reason'))}",
    "checker.verdict": _verdict,
    "plan.routed": lambda p: f"Routed to {LANE_NAMES.get(str(p.get('lane')), str(p.get('lane')))}",
    "draft.created": lambda p: (
        "Created the " + ("meeting invitation" if p.get("kind") == "meeting_invite" else "plan") + " draft"
    ),
    "approval.requested": _approval_requested,
    "review.opened": lambda p: f"{p.get('user_name') or 'The advisor'} opened the plan",
    "edit.denied": _edit_denied,
    "approval.denied": _approval_denied,
    "approval.recorded": _approval,
    "draft.released": lambda p: (
        "Released the "
        + ("meeting invitation" if p.get("kind") == "meeting_invite" else "plan")
        + " draft to the advisor"
    ),
    "run.completed": lambda p: "Run completed",
    "run.failed": lambda p: f"Run failed: {_short(p.get('error'))}",
    "insight.created": lambda p: f"Insight: {_short(p.get('headline'))}",
    "ask.answered": lambda p: f"Answered: {_short(p.get('question'))}",
}

EVENT_KINDS: tuple[str, ...] = tuple(TITLES)


def title_for(kind: str, payload: dict[str, Any] | None = None) -> str:
    if kind not in TITLES:
        raise ValueError(f"unknown audit event kind: {kind}")
    return TITLES[kind](payload or {})


class AuditWriter:
    """Appends audit events. This and the stores' read methods are the whole audit API."""

    def __init__(self, store: AuditStore) -> None:
        self._store = store

    async def write(
        self,
        kind: str,
        run: RunContext,
        actor: str,
        payload: dict[str, Any] | None = None,
        *,
        title: str | None = None,
        duration_ms: int | None = None,
        tokens_in: int | None = None,
        tokens_out: int | None = None,
        cost_usd: float | None = None,
    ) -> AuditEvent:
        """Append one event. `kind` must be one of EVENT_KINDS, with or without a title.

        The row names the person the work belongs to, taken from the run context.
        A row that holds unchecked model text is marked, and always gets the
        standard title, which says so. A title passed in cannot hide that.
        """
        payload = dict(payload or {})
        if kind in UNCHECKED_KINDS:
            payload[UNCHECKED] = True
        # The kind is checked first, so passing a title cannot get an unknown kind into the log.
        standard_title = title_for(kind, payload)
        if payload.get(UNCHECKED):
            title = None
        return await self._store.append(
            NewAuditEvent(
                run_id=run.run_id,
                plan_id=run.plan_id,
                household_id=run.household_id,
                actor=actor,
                user_id=run.user_id,
                kind=kind,
                title=title or standard_title,
                payload=payload,
                duration_ms=duration_ms,
                tokens_in=tokens_in,
                tokens_out=tokens_out,
                cost_usd=cost_usd,
            )
        )
