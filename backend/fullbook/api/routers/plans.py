"""The morning queue and everything an advisor does to one plan."""

from __future__ import annotations

from typing import Literal

from fastapi import APIRouter
from fastapi.responses import JSONResponse

from fullbook.agents.plan_graph import AdvisorDecision, DecisionOutcome, write_edit_denied
from fullbook.domain.gateway_types import Draft
from fullbook.domain.models import (
    ApproveRequest,
    AuditEvent,
    EditValidationRequest,
    EditValidationResponse,
    Plan,
    PlanDetail,
    PlanStatus,
    QueueItem,
    RejectRequest,
    User,
)
from fullbook.domain.runtime import RunContext
from fullbook.governance.approvals import validate_edits
from fullbook.governance.evidence import cited_refs

from ..deps import KNOWN_USER, AgentsDep, UserDep, fail

router = APIRouter()


async def _plan(agents, plan_id: str) -> Plan:
    plan = await agents.runtime.stores.plans.get(plan_id)
    if plan is None:
        fail(404, f"There is no plan {plan_id}.")
    return plan


async def _detail(agents, plan: Plan, user: User) -> PlanDetail:
    stores = agents.runtime.stores
    return PlanDetail(
        plan=plan,
        # Only refs the plan's own run read can be resolved, so nothing else can be shown as a source.
        evidence=await stores.evidence.get_many(plan.run_id, cited_refs(plan)),
        profile=await agents.book.profile(plan.household_id, user_id=user.user_id),
        insights=sorted(await stores.insights.list_insights(plan.household_id), key=lambda i: i.insight_id),
    )


def _context(plan: Plan, user: User) -> RunContext:
    """The plan's run, with the person who is acting on it now."""
    return RunContext(run_id=plan.run_id, plan_id=plan.plan_id, household_id=plan.household_id, user_id=user.user_id)


def _not_waiting(plan: Plan) -> str:
    return f"This plan is {plan.status.value.replace('_', ' ')}. It is not waiting for a decision."


@router.get("/queue", response_model=list[QueueItem])
async def queue(agents: AgentsDep, user: UserDep) -> list[QueueItem]:
    return await agents.book.queue(user_id=user.user_id)


@router.get("/plans/{plan_id}", response_model=PlanDetail)
async def plan_detail(plan_id: str, agents: AgentsDep, user: UserDep) -> PlanDetail:
    return await _detail(agents, await _plan(agents, plan_id), user)


@router.post("/plans/{plan_id}/review-opened")
async def review_opened(plan_id: str, agents: AgentsDep, user: UserDep) -> dict[str, bool]:
    """Record that this person opened the plan. Once for each person and plan."""
    plan = await _plan(agents, plan_id)
    actor = f"user:{user.user_id}"
    events = await agents.runtime.stores.audit.for_plan(plan_id)
    if not any(e.kind == "review.opened" and e.actor == actor for e in events):
        await agents.runtime.audit.write(
            "review.opened", _context(plan, user), actor, {"user_id": user.user_id, "user_name": user.name}
        )
    return {"ok": True}


@router.post("/plans/{plan_id}/edits/validate", response_model=EditValidationResponse)
async def validate(
    plan_id: str, body: EditValidationRequest, agents: AgentsDep, user: UserDep
) -> EditValidationResponse:
    """Run the policy on the advisor's edits, before anything is approved.

    It is the same `decide()` that judged the planner's proposals, and it reads
    the customer's records again.
    """
    plan = await _plan(agents, plan_id)
    if plan.status != PlanStatus.ready:
        fail(409, _not_waiting(plan))
    run = _context(plan, user)
    check = await validate_edits(plan, body.edits, agents.runtime.tools.policy_context(run))
    if not check.allowed:
        await write_edit_denied(agents.runtime, run, user, body.edits, check)
    return check.response


async def _after_decision(agents, outcome: DecisionOutcome, user: User) -> PlanDetail | JSONResponse:
    """The response for a decision: the plan as it now stands, or why nothing was decided."""
    refusal = outcome.refusal.model_dump(mode="json") if outcome.refusal else {}
    if outcome.status == "edits_refused" and outcome.refusal is not None:
        return JSONResponse(status_code=409, content={"detail": "An edit was refused by policy.", **refusal})
    if outcome.status == "records_changed":
        return JSONResponse(status_code=409, content={"detail": outcome.error, **refusal})
    if outcome.status == "forbidden":
        # Rule R8: this person may not approve a plan in this lane.
        return JSONResponse(status_code=403, content={"detail": outcome.error, **refusal})
    if outcome.status == "edits_invalid":
        fail(422, f"The edit is not valid: {outcome.error}.")
    if outcome.status in ("blocked", "stale"):
        fail(409, outcome.error or "This plan cannot be approved.")
    if outcome.status == "not_waiting":
        fail(409, _not_waiting(outcome.plan))
    return await _detail(agents, outcome.plan, user)


@router.post(
    "/plans/{plan_id}/approve",
    response_model=PlanDetail,
    responses={
        403: {"model": EditValidationResponse, "description": "Rule R8: this user may not approve this plan."},
        409: {
            "model": EditValidationResponse,
            "description": "An edit was refused by policy, the plan is not the one that was reviewed, "
            "the customer's records changed, or the plan cannot be approved.",
        },
    },
)
async def approve(plan_id: str, body: ApproveRequest, agents: AgentsDep, user: UserDep):
    """Approve the plan, with any edits, and release its drafts.

    This is the only place an approval starts. The body must name the plan
    version and the drafts that were on screen. The graph then runs the policy
    again on every recommendation, applies the edits, works out the lane again,
    checks that this user may approve a plan in that lane (rule R8), records
    the approval, mints the token from the stored approval and releases the drafts.
    """
    await _plan(agents, plan_id)
    decision = AdvisorDecision(
        decision="approved",
        user=user,
        reason=(body.reason or "").strip() or None,
        edits=body.edits,
        review_seconds=max(0, body.review_seconds),
        opened_refs=body.opened_refs,
        plan_version=body.plan_version,
        draft_ids=body.draft_ids,
    )
    return await _after_decision(agents, await agents.plans.decide(plan_id, decision), user)


@router.post("/plans/{plan_id}/reject", response_model=PlanDetail)
async def reject(plan_id: str, body: RejectRequest, agents: AgentsDep, user: UserDep):
    await _plan(agents, plan_id)
    if not body.reason.strip():
        fail(422, "A reason is needed to reject a plan.")
    decision = AdvisorDecision(
        decision="rejected", user=user, reason=body.reason.strip(), review_seconds=max(0, body.review_seconds)
    )
    return await _after_decision(agents, await agents.plans.decide(plan_id, decision), user)


@router.get("/plans/{plan_id}/audit", response_model=list[AuditEvent], dependencies=[KNOWN_USER])
async def plan_audit(plan_id: str, agents: AgentsDep) -> list[AuditEvent]:
    await _plan(agents, plan_id)
    return await agents.runtime.stores.audit.for_plan(plan_id)


@router.get("/plans/{plan_id}/draft", response_model=Draft)
async def plan_draft(
    plan_id: str, agents: AgentsDep, user: UserDep, kind: Literal["plan", "meeting_invite"] = "plan"
) -> Draft:
    """One of the plan's two drafts: the plan document, or with `kind=meeting_invite` the meeting invitation."""
    plan = await _plan(agents, plan_id)
    if kind == "meeting_invite":
        if not plan.invite_draft_id:
            fail(404, "This plan has no meeting invitation draft.")
        return await agents.book.draft(plan.invite_draft_id, user_id=user.user_id)
    if not plan.draft_id:
        fail(404, "This plan has no document yet.")
    return await agents.book.draft(plan.draft_id, user_id=user.user_id)
