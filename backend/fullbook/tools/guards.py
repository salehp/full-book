"""Guards: the rules a tool declares on its spec, run by the executor before the tool.

A guard is a small function that turns a tool call into a policy action and
asks `decide()`. The executor runs the guards a spec names, in order, and stops
at the first refusal. It does not know any tool by name: to put a rule on a
tool, name the guard on the tool's spec in catalogue.py.

Every tool that writes must name at least one guard. The spec refuses to be
built without one, and a test checks the catalogue.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from pydantic import BaseModel

from fullbook.domain.models import Decision
from fullbook.domain.runtime import RunContext
from fullbook.governance.policy import CreateDraft, CreateMeetingInvite, PolicyContext, ReleaseDraft, decide
from fullbook.stores.protocols import PlanStore

from .catalogue import APPROVAL_TOKEN, CHECKED_PLAN, NO_OUTREACH_IF_OPTED_OUT
from .spec import ToolSpec


@dataclass(frozen=True)
class GuardedCall:
    """What a guard is given: who is calling what, with the validated arguments."""

    actor: str
    spec: ToolSpec
    arguments: BaseModel
    run: RunContext
    policy: PolicyContext
    plans: PlanStore | None  # the app's plan store, for the guard that looks at the stored plan


Guard = Callable[[GuardedCall], Awaitable[Decision]]


async def no_outreach_if_opted_out(call: GuardedCall) -> Decision:
    """Rule R4. The policy reads the customer's consent itself."""
    return await decide(CreateMeetingInvite(household_id=str(getattr(call.arguments, "household_id", ""))), call.policy)


async def approval_token(call: GuardedCall) -> Decision:
    """Rule R5. The token must be signed, in date, and for this draft, this run's plan and its stored version.

    The version is read here from the app's plan store. It is not taken from
    the caller. So a token that was minted for an older version of the plan
    releases nothing. Without a stored plan there is no version to hold the
    token to, and the rule refuses.
    """
    plan_id = call.run.plan_id
    plan = await call.plans.get(plan_id) if call.plans is not None and plan_id else None
    return await decide(
        ReleaseDraft(
            draft_id=str(getattr(call.arguments, "draft_id", "")),
            approval_token=getattr(call.arguments, "approval_token", None),
            plan_id=plan_id,
            version=plan.version if plan is not None else None,
            plan_found=plan is not None,
        ),
        call.policy,
    )


async def checked_plan(call: GuardedCall) -> Decision:
    """Rule R13. Only the stored version of a plan that has passed the check step may be drafted.

    The guard looks the plan up in the app's own plan store. Without a plan
    store nothing can be shown to have been checked, so the rule refuses.
    """
    plan_id = str(getattr(call.arguments, "plan_id", ""))
    plan = await call.plans.get(plan_id) if call.plans is not None and plan_id else None
    return await decide(
        CreateDraft(
            plan_id=plan_id,
            version=int(getattr(call.arguments, "version", 0)),
            plan_found=plan is not None,
            plan_checked=plan is not None and plan.checker is not None,
            stored_version=plan.version if plan is not None else None,
        ),
        call.policy,
    )


GUARDS: dict[str, Guard] = {
    NO_OUTREACH_IF_OPTED_OUT: no_outreach_if_opted_out,
    APPROVAL_TOKEN: approval_token,
    CHECKED_PLAN: checked_plan,
}

# Which rule each guard enforces, for the Controls screen.
GUARD_RULES: dict[str, str] = {
    NO_OUTREACH_IF_OPTED_OUT: "R4-no-outreach-if-opted-out",
    APPROVAL_TOKEN: "R5-approval-token",
    CHECKED_PLAN: "R13-checked-before-draft",
}
