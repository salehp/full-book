"""Health, status, metrics, controls and the whole audit log.

There is no reset endpoint. The demo reset is an admin job: `make demo-reset`.
"""

from __future__ import annotations

import statistics

from fastapi import APIRouter, Query

from fullbook.agents.book import SCREEN_RUN_ID, latest_plans
from fullbook.domain.models import AuditEvent, AuditFilters, ControlsView, Metrics, PlanStatus, SystemStatus
from fullbook.model.factory import live_runs_available, model_info
from fullbook.tools.executor import controls_view

from ..deps import KNOWN_USER, AgentsDep, UserDep

router = APIRouter()

# Every refusal the governance layer recorded: proposals, tool calls, edits and approvals.
DENIAL_KINDS = ("recommendation.denied", "tool.denied", "edit.denied", "approval.denied")
NOT_PREPARED = (PlanStatus.drafting, PlanStatus.failed)
APPROVED = (PlanStatus.approved, PlanStatus.released)
# A read made for a screen is written under the run of screen reads, with the person as the actor.
PERSON_PREFIX = "user:"


@router.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}


@router.get("/status", response_model=SystemStatus)
async def status(agents: AgentsDep, user: UserDep) -> SystemStatus:
    settings = agents.runtime.settings
    return SystemStatus(
        model=model_info(),
        # False with the scripted provider, or when the provider's key is missing.
        # A run started then uses the scripted model.
        live_runs_available=live_runs_available(),
        as_of_date=settings.as_of_date.isoformat(),
        bank_name=settings.bank_name,
        user=user,
    )


@router.get("/metrics", response_model=Metrics)
async def metrics(agents: AgentsDep, user: UserDep) -> Metrics:
    stores = agents.runtime.stores
    book = await agents.book.households(user_id=user.user_id)
    # The same rows as the queue: the plan shown for each household. A plan that a
    # newer one has replaced is not counted here, so every figure agrees with the queue.
    plans = [p for p in await latest_plans(stores) if p.status not in NOT_PREPARED]
    approved = [p.approval for p in plans if p.status in APPROVED and p.approval is not None]
    return Metrics(
        households_in_book=len(book),
        households_uncovered=sum(1 for h in book if not h.covered),
        plans_prepared=len(plans),
        awaiting_review=sum(1 for p in plans if p.status == PlanStatus.ready),
        approved=len(approved),
        median_review_seconds=round(statistics.median(a.review_seconds for a in approved)) if approved else None,
        edit_rate=sum(1 for a in approved if a.edits) / len(approved) if approved else None,
        policy_denials=sum([await stores.audit.count(kind) for kind in DENIAL_KINDS]),
        statements_dropped=sum(len(p.dropped_statements) for p in plans),
    )


@router.get("/controls", response_model=ControlsView, dependencies=[KNOWN_USER])
async def controls() -> ControlsView:
    return controls_view()


@router.get("/audit", response_model=list[AuditEvent], dependencies=[KNOWN_USER])
async def audit(
    agents: AgentsDep,
    limit: int = Query(200, ge=1, le=2000),
    actor: str | None = None,
    kind: str | None = None,
    household_id: str | None = None,
    plan_id: str | None = None,
    screen_reads: bool = True,
) -> list[AuditEvent]:
    """The audit trail, newest first. The filters run over the whole trail, before the limit.

    `actor` is an agent id or "user:<user_id>", and `kind` is an event kind.
    With `screen_reads=false` the rows that only record a person opening a
    screen are left out. The audit screen asks for that unless told otherwise.
    """
    return await agents.runtime.stores.audit.search(
        actor=actor or None,
        kind=kind or None,
        household_id=household_id or None,
        plan_id=plan_id or None,
        hide_run_id=None if screen_reads else SCREEN_RUN_ID,
        hide_actor_prefix=PERSON_PREFIX,
        limit=limit,
    )


@router.get("/audit/filters", response_model=AuditFilters, dependencies=[KNOWN_USER])
async def audit_filters(agents: AgentsDep) -> AuditFilters:
    """Every actor and every kind the whole trail holds, so a filter can name any of them."""
    actors, kinds = await agents.runtime.stores.audit.actors_and_kinds()
    return AuditFilters(actors=actors, kinds=kinds)
