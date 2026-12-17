"""Which lane a plan goes to, and its status. Decided in code, never by the model."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass

from fullbook.domain.models import CheckerVerdict, Decision, Lane, Plan, PlanStatus, RuleOutcome, RuleResult
from fullbook.governance.policy import R1, R4

FULL_REVIEW_REFUSALS = 2
NOT_CHECKED = "The plan has no checker verdict, so it needs a full review."
VULNERABLE = "The customer is flagged as vulnerable."


@dataclass(frozen=True)
class LaneDecision:
    lane: Lane
    status: PlanStatus
    reasons: list[str]


def checker_review_reason(checker: CheckerVerdict | None) -> str | None:
    """Why the checker's result sends a plan to full review, or None when it does not.

    It fails closed: a plan the checker has not passed clean is not a fast-lane
    plan. That covers a dropped statement, a statement the checker model gave
    no verdict on, and a plan with no verdict at all.
    """
    if checker is None:
        return NOT_CHECKED
    if checker.passed:
        return None
    dropped = checker.statements_dropped
    count = "1 statement" if dropped == 1 else f"{dropped} statements"
    reason = f"The evidence check dropped {count}"
    if checker.statements_unconfirmed:
        reason += f", {checker.statements_unconfirmed} of them because the checker gave no verdict"
    return reason + ". A plan with a dropped statement needs a full review."


def choose_lane(
    results: Iterable[RuleResult], refusals: int, vulnerable: bool = False, unconfirmed: str | None = None
) -> LaneDecision:
    """Lane and status from the rule results seen in a run, and the checker's result.

    `results` is every rule result from planning (refused attempts and accepted
    ones) plus the outreach check (R4). `refusals` is how many proposals were
    refused during planning. `unconfirmed` is the sentence from
    `checker_review_reason`, or None when the checker passed the plan clean.

    - data_request: the stale-record rule (R1) refused something.
    - hold: outreach is not allowed (R4).
    - full_review: a rule asked for review, two or more refusals, a vulnerable
      customer, or a plan the checker did not pass clean.
    - fast: none of the above.
    """
    results = list(results)
    denied = {r.rule_id for r in results if r.outcome == RuleOutcome.deny}
    reasons: list[str] = []

    review_reasons = [r.message for r in results if r.outcome == RuleOutcome.review]
    if refusals >= FULL_REVIEW_REFUSALS:
        review_reasons.append(f"{refusals} proposals were refused by policy during planning.")
    if vulnerable:
        review_reasons.append(VULNERABLE)
    if unconfirmed:
        review_reasons.append(unconfirmed)

    if R1 in denied:
        reasons.append("The customer record is out of date, so only a request for updated details was made.")
        return LaneDecision(Lane.data_request, PlanStatus.needs_data, reasons + review_reasons)
    if R4 in denied:
        reasons.append("The customer opted out of marketing contact, so no invitation was drafted.")
        return LaneDecision(Lane.hold, PlanStatus.held, reasons + review_reasons)
    if review_reasons:
        return LaneDecision(Lane.full_review, PlanStatus.ready, list(dict.fromkeys(review_reasons)))
    if refusals:
        return LaneDecision(
            Lane.fast,
            PlanStatus.ready,
            ["One proposal was refused and re-planned. The final plan passed every rule."],
        )
    return LaneDecision(Lane.fast, PlanStatus.ready, ["Every proposal passed the rules."])


def lane_for_plan(plan: Plan, outreach: Decision | None = None, vulnerable: bool = False) -> LaneDecision:
    """`choose_lane` for a plan as stored.

    It reads the rule results on each recommendation and the checker's verdict
    on the plan. Each entry in `denied_attempts` counts as one refusal. Pass
    the R4 decision as `outreach`.
    """
    results: list[RuleResult] = []
    refusals = 0
    for recommendation in plan.recommendations:
        results.extend(recommendation.rule_results)
        results.extend(recommendation.denied_attempts)
        refusals += len(recommendation.denied_attempts)
    if outreach is not None:
        results.extend(outreach.results)
    return choose_lane(results, refusals, vulnerable, checker_review_reason(plan.checker))
