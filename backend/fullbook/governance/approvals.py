"""Approval tokens, what an approval is bound to, and advisor edits.

Token format (contracts.md section 2):

    base64url(json) + "." + base64url(hmac_sha256(json, APPROVAL_SIGNING_KEY))

where json is {"plan_id", "version", "draft_ids", "approver", "approver_role",
"approval_id", "exp"} and `exp` is a Unix time. A token is issued only by
`issue_approval_token`, which reads the stored approval and takes the approver
from it. The drafts gateway verifies the token again before it releases anything.

Honest limit: the key is shared with the drafts gateway, so the gateway can
check that the app signed the token but not that a person approved. An
asymmetric key held only by the approval path is the production answer.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import time
from dataclasses import dataclass, field
from datetime import UTC, datetime

from pydantic import BaseModel, ValidationError

from fullbook.domain.models import Decision, Edit, EditValidationResponse, Plan, Recommendation, RuleResult
from fullbook.domain.text import plan_headline, recommendation_title
from fullbook.governance.policy import PolicyContext, ProposeRecommendation, decide
from fullbook.stores.protocols import ApprovalStore

TOKEN_LIFETIME_SECONDS = 600


class ApprovalTokenError(Exception):
    """The token is missing, malformed, forged, expired, or for something else."""


class NotApproved(Exception):
    """A token was asked for, but there is no stored approval that covers it."""


class ApprovalClaims(BaseModel):
    plan_id: str
    version: int
    draft_ids: list[str]
    approver: str  # the user id of the person who approved
    approver_role: str
    approval_id: str  # the stored approval this token was issued from
    exp: int


def _b64(data: bytes) -> str:
    # Padding is kept, so any base64url decoder accepts the token.
    return base64.urlsafe_b64encode(data).decode("ascii")


def _unb64(text: str) -> bytes:
    try:
        return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))
    except (binascii.Error, ValueError) as exc:
        raise ApprovalTokenError("it is not valid base64url") from exc


def _signature(body: bytes, key: str) -> bytes:
    return hmac.new(key.encode("utf-8"), body, hashlib.sha256).digest()


def _sign_claims(claims: ApprovalClaims, key: str) -> str:
    """Sign a set of claims. Private: the only caller in the app is `issue_approval_token`.

    A test reads the source of the whole package and fails if anything else
    calls this. Tests that need a token for a made-up approval call it directly.
    """
    body = json.dumps(claims.model_dump(), separators=(",", ":")).encode("utf-8")
    return f"{_b64(body)}.{_b64(_signature(body, key))}"


async def issue_approval_token(
    approvals: ApprovalStore,
    *,
    plan_id: str,
    version: int,
    draft_ids: list[str],
    key: str,
    now: float | None = None,
    lifetime_seconds: int = TOKEN_LIFETIME_SECONDS,
) -> str:
    """Mint the token for a release. This is the only way to get one.

    It reads the approval from the approval store. There must be one for this
    plan, it must be an approval and not a rejection, and it must be for this
    plan version. The approver and their role are taken from the stored record,
    never from the caller. Raises NotApproved otherwise.
    """
    approval = await approvals.get_for_plan(plan_id)
    if approval is None:
        raise NotApproved(f"There is no stored approval for {plan_id}.")
    if approval.decision != "approved":
        raise NotApproved(f"The stored decision for {plan_id} is {approval.decision}, not approved.")
    if approval.version != version:
        raise NotApproved(
            f"The stored approval for {plan_id} is for version {approval.version}, not version {version}."
        )
    if not draft_ids:
        raise NotApproved(f"No drafts were named for {plan_id}.")
    issued = time.time() if now is None else now
    claims = ApprovalClaims(
        plan_id=plan_id,
        version=version,
        draft_ids=list(draft_ids),
        approver=approval.approver.user_id,
        approver_role=approval.approver.role,
        approval_id=approval.approval_id,
        exp=int(issued) + lifetime_seconds,
    )
    return _sign_claims(claims, key)


def verify_approval_token(
    token: str,
    key: str,
    *,
    now: float | None = None,
    plan_id: str | None = None,
    version: int | None = None,
    draft_id: str | None = None,
) -> ApprovalClaims:
    """Check the signature and the expiry, and any of plan, version and draft that are given.

    Raises ApprovalTokenError with a plain-English reason.
    """
    parts = token.split(".") if isinstance(token, str) else []
    if len(parts) != 2 or not all(parts):
        raise ApprovalTokenError("it does not have two parts")
    body, signature = _unb64(parts[0]), _unb64(parts[1])
    if not hmac.compare_digest(signature, _signature(body, key)):
        raise ApprovalTokenError("the signature does not match")
    try:
        claims = ApprovalClaims.model_validate(json.loads(body))
    except (ValueError, ValidationError) as exc:
        raise ApprovalTokenError("its contents cannot be read") from exc
    if claims.exp < (time.time() if now is None else now):
        raise ApprovalTokenError("it has expired")
    if plan_id is not None and claims.plan_id != plan_id:
        raise ApprovalTokenError(f"it is for plan {claims.plan_id}, not {plan_id}")
    if version is not None and claims.version != version:
        raise ApprovalTokenError(f"it is for version {claims.version}, not version {version}")
    if draft_id is not None and draft_id not in claims.draft_ids:
        raise ApprovalTokenError(f"it does not cover draft {draft_id}")
    return claims


def approval_id_for(plan_id: str) -> str:
    """One approval record for each plan, so a resumed graph cannot write a second."""
    return f"APR-{plan_id.removeprefix('PLAN-')}"


# ---- what an approval is bound to ----------------------------------------


def plan_draft_ids(plan: Plan) -> list[str]:
    """The drafts of the plan as stored: the plan document, then the invitation if there is one."""
    return [draft_id for draft_id in (plan.draft_id, plan.invite_draft_id) if draft_id]


def binding_problem(plan: Plan, reviewed_version: int | None, reviewed_draft_ids: list[str] | None) -> str | None:
    """A sentence when the approval is not for the plan as stored, or None when it is.

    The approver names the plan version and the draft ids that were on screen.
    If either differs from the stored plan, they approved something else, and
    nothing may be released.
    """
    if reviewed_version is None or reviewed_draft_ids is None:
        return (
            "The approval does not say which plan version and drafts were reviewed. Open the plan and approve it there."
        )
    if reviewed_version != plan.version:
        return (
            f"This plan has changed since it was opened. Version {reviewed_version} was reviewed "
            f"and the plan is now at version {plan.version}. Open it again before approving."
        )
    if sorted(reviewed_draft_ids) != sorted(plan_draft_ids(plan)):
        return "The drafts of this plan are not the ones that were reviewed. Open the plan again before approving."
    return None


# ---- advisor edits -------------------------------------------------------


class EditError(ValueError):
    """The edit itself makes no sense: unknown recommendation, or a value of the wrong type."""


@dataclass
class EditCheck:
    """The result of running the policy on a plan's recommendations, with any edits applied."""

    response: EditValidationResponse
    # The decision for each recommendation that was judged, by recommendation_id.
    decisions: dict[str, Decision] = field(default_factory=dict)
    # The recommendations the edits touch. A refusal on any other line means
    # the records changed since the plan was prepared.
    edited_ids: set[str] = field(default_factory=set)

    @property
    def allowed(self) -> bool:
        return self.response.allowed

    @property
    def refused_id(self) -> str | None:
        """The first recommendation the policy refused, if any."""
        return next((rid for rid, decision in self.decisions.items() if not decision.allowed), None)

    @property
    def refusal(self) -> RuleResult | None:
        refused = self.refused_id
        return self.decisions[refused].denials[0] if refused else None

    @property
    def rulebook_version(self) -> str | None:
        return next((d.rulebook_version for d in self.decisions.values()), None)


def _edited(recommendation: Recommendation, edits: list[Edit]) -> tuple[float | None, str | None, bool]:
    """The amount and portfolio after the edits, and whether the line is removed."""
    amount, portfolio_id, removed = recommendation.amount, recommendation.portfolio_id, False
    for edit in edits:
        if edit.field == "remove":
            removed = True
        elif edit.field == "amount":
            if isinstance(edit.new, bool) or not isinstance(edit.new, (int, float)):
                raise EditError("an edited amount must be a number")
            amount = float(edit.new)
        elif edit.field == "portfolio_id":
            if not isinstance(edit.new, str) or not edit.new:
                raise EditError("an edited portfolio must be a portfolio id")
            portfolio_id = edit.new
    return amount, portfolio_id, removed


def _group(plan: Plan, edits: list[Edit]) -> dict[str, list[Edit]]:
    known = {r.recommendation_id for r in plan.recommendations}
    grouped: dict[str, list[Edit]] = {}
    for edit in edits:
        if edit.recommendation_id not in known:
            raise EditError(f"plan {plan.plan_id} has no recommendation {edit.recommendation_id}")
        grouped.setdefault(edit.recommendation_id, []).append(edit)
    return grouped


def _fact(results: list[RuleResult], key: str) -> str | None:
    """A fact the policy read from the records, for example the portfolio name."""
    return next((r.facts[key] for r in results if r.facts.get(key)), None)


async def validate_edits(plan: Plan, edits: list[Edit], ctx: PolicyContext, *, every: bool = False) -> EditCheck:
    """Run the same `decide()` on the advisor's edits as on the planner's proposals.

    The policy reads the customer's records again; it does not reuse the numbers
    from planning. Removing a recommendation is always allowed.

    With `every`, each recommendation that is left on the plan is judged again,
    edited or not. The approve path uses this, because the customer's records
    may have changed while the plan waited.
    """
    grouped = _group(plan, edits)
    decisions: dict[str, Decision] = {}
    results: list[RuleResult] = []
    for recommendation in plan.recommendations:
        mine = grouped.get(recommendation.recommendation_id, [])
        if not mine and not every:
            continue
        amount, portfolio_id, removed = _edited(recommendation, mine)
        if removed:
            continue
        decision = await decide(
            ProposeRecommendation(
                household_id=plan.household_id,
                kind=recommendation.kind,
                amount=amount,
                portfolio_id=portfolio_id,
            ),
            ctx,
        )
        decisions[recommendation.recommendation_id] = decision
        results.extend(decision.results)
    allowed = all(d.allowed for d in decisions.values())
    return EditCheck(
        response=EditValidationResponse(allowed=allowed, results=results),
        decisions=decisions,
        edited_ids=set(grouped),
    )


def apply_edits(plan: Plan, edits: list[Edit], check: EditCheck, editor: str, now: datetime | None = None) -> Plan:
    """Return the plan with validated edits applied and its version raised by one.

    `check` must come from `validate_edits` for the same edits and must be allowed.
    With no edits the plan is returned unchanged. Titles and the headline are
    built again in code from the amounts the policy has just checked.
    """
    if not edits:
        return plan
    if not check.allowed:
        raise EditError("these edits were refused by policy and cannot be applied")
    grouped = _group(plan, edits)
    recommendations: list[Recommendation] = []
    for recommendation in plan.recommendations:
        if recommendation.recommendation_id not in grouped:
            recommendations.append(recommendation)
            continue
        amount, portfolio_id, removed = _edited(recommendation, grouped[recommendation.recommendation_id])
        if removed:
            continue
        decision = check.decisions.get(recommendation.recommendation_id)
        if decision is None:
            raise EditError("the edits do not match the check that was run")
        portfolio_name = recommendation.portfolio_name if portfolio_id == recommendation.portfolio_id else None
        for result in decision.results:
            if result.facts.get("portfolio_id") == portfolio_id and result.facts.get("portfolio_name"):
                portfolio_name = result.facts["portfolio_name"]
        counterparty = _fact(decision.results, "counterparty") or _fact(recommendation.rule_results, "counterparty")
        recommendations.append(
            recommendation.model_copy(
                update={
                    "amount": amount,
                    "portfolio_id": portfolio_id,
                    "portfolio_name": portfolio_name,
                    "title": recommendation_title(recommendation.kind, amount, portfolio_name, counterparty),
                    "rule_results": decision.results,
                    "edited_by": editor,
                }
            )
        )
    return plan.model_copy(
        update={
            "recommendations": recommendations,
            "headline": plan_headline(recommendations),
            "version": plan.version + 1,
            "updated_at": now or datetime.now(UTC),
        }
    )
