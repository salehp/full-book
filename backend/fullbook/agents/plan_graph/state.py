"""What the nodes of the plan graph pass to each other, and what a person's decision looks like."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Literal, TypedDict

from pydantic import BaseModel, Field

from fullbook.domain.models import Decision, Edit, EditValidationResponse, Plan, PlanStatus, RuleResult, User
from fullbook.domain.runtime import RunContext
from fullbook.governance.lane import LaneDecision, checker_review_reason, choose_lane

# A plan in one of these states is waiting for a person.
WAITING = (PlanStatus.ready, PlanStatus.needs_data, PlanStatus.held)

# Ways a pass through `release` can end with the plan still waiting for a decision.
STILL_WAITING = ("blocked", "stale", "forbidden", "records_changed", "edits_refused", "edits_invalid")


class PlanState(TypedDict, total=False):
    """What the nodes pass to each other. Every value is plain JSON, so any checkpointer can store it."""

    run_id: str
    plan_id: str
    household_id: str
    provider: str  # "scripted", or the configured model provider
    started_by: str | None  # the user who started the run; empty for the overnight job
    brief: dict[str, Any]  # the PlannerBrief written by `gather`
    unchecked_plan: dict[str, Any] | None  # the plan as the planner left it, until `check` has run
    unattached_refusals: list[dict[str, Any]]  # refusals with no accepted proposal after them
    decision: dict[str, Any] | None  # the AdvisorDecision the graph was resumed with
    outcome: str | None  # how the last pass through `release` ended
    refusal: dict[str, Any] | None  # the EditValidationResponse, when the policy refused
    error: str | None  # why the approval may not be given, or why the edits could not be read


class PlanRunError(Exception):
    """The run cannot continue. The message is plain English and is shown to the advisor."""


class AdvisorDecision(BaseModel):
    """What a person decided. This is the value the graph is resumed with."""

    decision: Literal["approved", "rejected"]
    user: User  # from the API's identity check
    reason: str | None = None
    edits: list[Edit] = Field(default_factory=list)
    review_seconds: int = 0
    opened_refs: list[str] = Field(default_factory=list)
    # What the person had on screen. An approval without these is refused.
    plan_version: int | None = None
    draft_ids: list[str] | None = None


@dataclass(frozen=True)
class DecisionOutcome:
    """How a decision ended.

    released, rejected: done. Every other status leaves the plan waiting, with
    the reason in `error` and, when the policy refused, the rule results in `refusal`.
    - blocked: this plan cannot be approved as it stands (a data request, a held plan, an older plan, no note)
    - stale: the approval names a plan version or drafts that are not the stored ones
    - forbidden: rule R8, this person may not approve a plan in this lane
    - records_changed: the policy now refuses a recommendation the advisor did not edit, or the outreach
    - edits_refused, edits_invalid: an edit was refused by the policy, or could not be read
    - not_waiting: the plan has already been decided, or is not ready
    """

    status: Literal[
        "released",
        "rejected",
        "edits_refused",
        "edits_invalid",
        "blocked",
        "stale",
        "forbidden",
        "records_changed",
        "not_waiting",
    ]
    plan: Plan
    refusal: EditValidationResponse | None = None
    error: str | None = None


@dataclass(frozen=True)
class StillWaiting:
    """An approval that was not given. The release node turns it into graph state."""

    outcome: str
    error: str | None = None
    refusal: EditValidationResponse | None = None

    def state(self) -> PlanState:
        return {
            "decision": None,
            "outcome": self.outcome,
            "error": self.error,
            "refusal": self.refusal.model_dump(mode="json") if self.refusal else None,
        }


def run_context(state: PlanState, user_id: str | None = None) -> RunContext:
    """The run context for a step. The user is whoever started the run, or `user_id` when a person is acting now."""
    return RunContext(
        run_id=state["run_id"],
        plan_id=state["plan_id"],
        household_id=state["household_id"],
        user_id=user_id or state.get("started_by"),
    )


def lane_for(plan: Plan, state: PlanState, *checks: Decision, vulnerable: bool) -> LaneDecision:
    """The lane for the plan as it stands, from every rule result seen in the run and the checker's result.

    `checks` are decisions the caller asked for itself. They add rule results
    but are not counted as refused proposals. `vulnerable` is the flag on the
    customer record as the policy has just read it (`customer_is_vulnerable`).
    It is never taken from the brief, which is a copy made when the run began.
    """
    unattached = [RuleResult.model_validate(r) for r in state.get("unattached_refusals") or []]
    results: list[RuleResult] = list(unattached)
    refusals = len(unattached)
    for recommendation in plan.recommendations:
        results += recommendation.rule_results + recommendation.denied_attempts
        refusals += len(recommendation.denied_attempts)
    for check in checks:
        results += check.results
    return choose_lane(results, refusals, vulnerable, checker_review_reason(plan.checker))
