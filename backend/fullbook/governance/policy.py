"""The policy function. Every rule in the rule book (R1 to R13) is judged by `decide()`.

Not every control is a rule. Three checks on an approval are plain code with no
rule id: whether the plan can be approved at all (`why_not_approvable`), whether
the approval names the version and drafts that were reviewed (`binding_problem`),
and the note a full review needs. The evidence checks and the choice of lane are
plain code too, in this package.

`decide()` is plain Python with no model call. For any rule about a customer it
reads the customer's records itself, through the tool executor as `system:policy`.
An amount in a proposal is only ever compared with those records. Nothing else
quoted by the model or typed by the advisor is used.

Who calls it:
- the planner's `propose_recommendation` tool, the advisor's edit check, and the
  approve path, which checks every recommendation again (rules R1, R9, R2, R3, R7);
- the approve path, for who may approve (R8);
- the tool executor, on every tool call: the run's budget (R10), the kill
  switch (R11), the caller's scope (R6), the household and plan of the run
  (R12), and the guards a tool declares (R4 before a meeting invitation, R5
  before a release, R13 before any draft);
- the place where model calls are made, for the run's budget (R10).

This package imports nothing from `fullbook.tools`. What the policy needs from
the tool layer it is handed in the PolicyContext, as two small protocols: a
reader for the customer's records, and the scope table.
"""

from __future__ import annotations

import math
import re
import time
from dataclasses import dataclass, field
from datetime import date, timedelta
from functools import lru_cache
from pathlib import Path
from typing import Annotated, Any, Literal, Protocol, TypeVar

import yaml
from pydantic import BaseModel, ConfigDict, Field, TypeAdapter, model_validator

from fullbook.config import get_settings
from fullbook.domain.errors import ToolCallError
from fullbook.domain.gateway_types import AccountsData, CashFlowSummary, Portfolio, Profile, RiskBand, ToolEnvelope
from fullbook.domain.models import Decision, Lane, RecommendationKind, RuleInfo, RuleOutcome, RuleResult
from fullbook.domain.runtime import RunContext
from fullbook.domain.text import fmt_money, name_list

POLICY_ACTOR = "system:policy"
AGENT_PREFIX = "agent:"
RULES_PATH = Path(__file__).parent / "rules" / "rules.yaml"

R1 = "R1-record-fresh"
R2 = "R2-shelf-and-suitability"
R3 = "R3-cash-floor"
R4 = "R4-no-outreach-if-opted-out"
R5 = "R5-approval-token"
R6 = "R6-tool-scope"
R7 = "R7-large-amount"
R8 = "R8-full-review-approver"
R9 = "R9-amount-on-record"
R10 = "R10-run-budget"
R11 = "R11-tools-switched-off"
R12 = "R12-run-binding"
R13 = "R13-checked-before-draft"


# ---- the rule book -------------------------------------------------------
#
# Each rule has its own parameter model. Unknown keys are refused, so a misspelt
# or missing key in rules.yaml stops the service at load, not inside a decision.


class _Strict(BaseModel):
    model_config = ConfigDict(extra="forbid", frozen=True)


class NoParameters(_Strict):
    pass


class RecordFreshParameters(_Strict):
    max_age_days: int = Field(gt=0)


class ShelfParameters(_Strict):
    risk_order: list[RiskBand] = Field(min_length=1)


class CashFloorParameters(_Strict):
    months_of_spending: int = Field(ge=0)
    commitment_window_days: int = Field(ge=0)
    round_down_to: float = Field(gt=0)


class LargeAmountParameters(_Strict):
    review_above: float = Field(gt=0)


class ApprovalTokenParameters(_Strict):
    token_lifetime_seconds: int = Field(gt=0)


class FullReviewApproverParameters(_Strict):
    approver_role: Literal["advisor", "supervisor"]


class AmountOnRecordParameters(_Strict):
    maturity_window_days: int = Field(gt=0)


class RunBudgetParameters(_Strict):
    max_tool_calls: int = Field(gt=0)
    max_model_calls: int = Field(gt=0)


RuleParameters = (
    NoParameters
    | RecordFreshParameters
    | ShelfParameters
    | CashFloorParameters
    | LargeAmountParameters
    | ApprovalTokenParameters
    | FullReviewApproverParameters
    | AmountOnRecordParameters
    | RunBudgetParameters
)

# The parameter model for each rule. A rule that is not listed here cannot be loaded.
PARAMETER_MODELS: dict[str, type[_Strict]] = {
    R1: RecordFreshParameters,
    R2: ShelfParameters,
    R3: CashFloorParameters,
    R4: NoParameters,
    R5: ApprovalTokenParameters,
    R6: NoParameters,
    R7: LargeAmountParameters,
    R8: FullReviewApproverParameters,
    R9: AmountOnRecordParameters,
    R10: RunBudgetParameters,
    R11: NoParameters,
    R12: NoParameters,
    R13: NoParameters,
}

# What a rule may be said to apply to: a recommendation kind or another action type.
AppliesTo = Literal[
    "invest_cash",
    "reinvest_maturing_cd",
    "consolidate_held_away",
    "request_data",
    "schedule_review",
    "create_meeting_invite",
    "release_draft",
    "call_tool",
    "approve_plan",
    "bind_to_run",
    "spend_budget",
    "create_draft",
]

P = TypeVar("P", bound=_Strict)


class Rule(_Strict):
    id: str
    version: str
    title: str
    description: str
    applies_to: list[AppliesTo] = Field(min_length=1)
    parameters: RuleParameters = NoParameters()

    @model_validator(mode="before")
    @classmethod
    def _typed_parameters(cls, data: Any) -> Any:
        """Parse `parameters` with the model that belongs to this rule id."""
        if not isinstance(data, dict):
            return data
        model = PARAMETER_MODELS.get(str(data.get("id")))
        if model is None:
            raise ValueError(f"there is no rule {data.get('id')!r}; the rules are {', '.join(PARAMETER_MODELS)}")
        raw = data.get("parameters") or {}
        return {**data, "parameters": raw if isinstance(raw, model) else model.model_validate(raw)}


class RuleBook(_Strict):
    version: str
    rules: list[Rule]

    @model_validator(mode="after")
    def _every_rule_once(self) -> RuleBook:
        ids = [rule.id for rule in self.rules]
        missing = [rule_id for rule_id in PARAMETER_MODELS if rule_id not in ids]
        repeated = sorted({rule_id for rule_id in ids if ids.count(rule_id) > 1})
        if missing or repeated:
            raise ValueError(
                "the rule book must hold each rule once"
                + (f"; missing: {', '.join(missing)}" if missing else "")
                + (f"; repeated: {', '.join(repeated)}" if repeated else "")
            )
        return self

    def get(self, rule_id: str) -> Rule:
        for rule in self.rules:
            if rule.id == rule_id:
                return rule
        raise KeyError(rule_id)

    def parameters(self, rule_id: str, model: type[P]) -> P:
        """The typed parameters of one rule."""
        parameters = self.get(rule_id).parameters
        if not isinstance(parameters, model):  # pragma: no cover - PARAMETER_MODELS fixes the type
            raise TypeError(f"{rule_id} does not have {model.__name__}")
        return parameters

    def infos(self) -> list[RuleInfo]:
        """The rules as shown on the Controls screen."""
        return [
            RuleInfo(
                rule_id=rule.id,
                version=rule.version,
                title=rule.title,
                description=rule.description,
                applies_to=list(rule.applies_to),
                parameters=rule.parameters.model_dump(mode="json"),
            )
            for rule in sorted(self.rules, key=_rule_number)
        ]


def _rule_number(rule: Rule) -> tuple[int, str]:
    """R2 before R10: rules are listed by their number, not by their spelling."""
    number = re.match(r"R(\d+)", rule.id)
    return (int(number.group(1)) if number else 0, rule.id)


@lru_cache
def load_rules(path: Path = RULES_PATH) -> RuleBook:
    return RuleBook.model_validate(yaml.safe_load(path.read_text(encoding="utf-8")))


# ---- actions -------------------------------------------------------------
#
# Everything the policy can be asked about is one of these. `type` tells them
# apart, so an action can be read from plain data without guessing.


class ProposeRecommendation(_Strict):
    """A recommendation: from the planner, from an advisor's edit, or checked again at approval."""

    type: Literal["propose_recommendation"] = "propose_recommendation"
    household_id: str
    kind: RecommendationKind
    amount: float | None = None
    portfolio_id: str | None = None


class CreateMeetingInvite(_Strict):
    type: Literal["create_meeting_invite"] = "create_meeting_invite"
    household_id: str


class ReleaseDraft(_Strict):
    type: Literal["release_draft"] = "release_draft"
    draft_id: str
    approval_token: str | None = None
    plan_id: str | None = None  # when given, the token must be for this plan
    version: int | None = None  # when given, the token must be for this version
    # False when the caller looked for the stored plan and found none. Then there is
    # no version to hold the token to, and the rule refuses. The tool guard sets it.
    plan_found: bool = True


class CallTool(_Strict):
    type: Literal["call_tool"] = "call_tool"
    agent: str
    tool_name: str


class BoundValue(_Strict):
    """One value a tool takes from the run: what the caller gave, and what the run holds."""

    name: Literal["household_id", "plan_id"]
    given: str | None = None
    of_run: str | None = None


class BindToRun(_Strict):
    """A caller that works on one household calls a tool that names a household or a plan."""

    type: Literal["bind_to_run"] = "bind_to_run"
    agent: str
    tool_name: str
    values: list[BoundValue]


class SpendBudget(_Strict):
    """One more tool call or model call in a run. `used` is how many were made before it."""

    type: Literal["spend_budget"] = "spend_budget"
    agent: str
    what: Literal["tool_call", "model_call"]
    used: int = Field(ge=0)


class CreateDraft(_Strict):
    """A draft is about to be saved. The facts about the stored plan come from the app's plan store."""

    type: Literal["create_draft"] = "create_draft"
    plan_id: str
    version: int
    plan_found: bool
    plan_checked: bool  # the check step has run and left its verdict on the plan
    stored_version: int | None = None


class ApprovePlan(_Strict):
    """A person approving a plan. The id and the role come from the API's identity check."""

    type: Literal["approve_plan"] = "approve_plan"
    plan_id: str
    lane: Lane  # the lane of the plan as it would be released, after any edits
    approver_id: str
    approver_role: Literal["advisor", "supervisor"]
    approver_name: str | None = None  # for the sentence a person reads; the rule judges the role


Action = Annotated[
    ProposeRecommendation
    | CreateMeetingInvite
    | ReleaseDraft
    | CallTool
    | ApprovePlan
    | BindToRun
    | SpendBudget
    | CreateDraft,
    Field(discriminator="type"),
]
ACTION: TypeAdapter[Action] = TypeAdapter(Action)


# ---- what the policy is handed by the tool layer -------------------------


class RecordReader(Protocol):
    """How the policy reads a customer's records.

    The tool layer hands the policy a reader that is already bound to the
    actor `system:policy`, so the policy cannot read as anyone else, and every
    read it makes is scope-checked and audited like any other tool call.
    """

    async def call(self, tool_name: str, arguments: dict[str, Any] | None, run: RunContext) -> ToolEnvelope: ...


class ScopeTable(Protocol):
    """Which tools exist and who may call them. Rule R6 asks; the tool layer answers."""

    def knows(self, tool_name: str) -> bool: ...

    def allows(self, actor: str, tool_name: str) -> bool: ...


@dataclass(frozen=True)
class ToolSwitches:
    """The kill switch (rule R11). Both values are settings, read when a context is made."""

    agent_tools_enabled: bool = True  # false: no agent may call any tool
    disabled_tools: frozenset[str] = frozenset()  # tools that nobody may call

    @classmethod
    def from_settings(cls) -> ToolSwitches:
        settings = get_settings()
        return cls(
            agent_tools_enabled=settings.agent_tools_enabled,
            disabled_tools=frozenset(settings.disabled_tool_names()),
        )


@dataclass(frozen=True)
class BudgetLimits:
    """Settings that tighten the run budget of rule R10. Zero means: use the rule's own number.

    A setting can only lower a limit. Raising one is a change to the rule file,
    which has a version.
    """

    max_tool_calls: int = 0
    max_model_calls: int = 0

    @classmethod
    def from_settings(cls) -> BudgetLimits:
        settings = get_settings()
        return cls(max_tool_calls=settings.run_max_tool_calls, max_model_calls=settings.run_max_model_calls)


@dataclass(frozen=True)
class PolicyContext:
    """What `decide()` needs besides the action.

    `records` is needed by the rules that read customer records (R1 to R4, R7,
    R9) and `scopes` by the tool-scope rule (R6). Both come from the tool
    layer. The other fields default to the settings and the rule file.

    One context reads each record at most once: what it has read is kept in
    `read`, so the decisions of one step share their reads. Make a new context
    to read the records again, as the approve path does.
    """

    run: RunContext
    records: RecordReader | None = None
    scopes: ScopeTable | None = None
    rules: RuleBook = field(default_factory=load_rules)
    as_of_date: date = field(default_factory=lambda: get_settings().as_of_date)
    signing_key: str = field(default_factory=lambda: get_settings().approval_signing_key.get_secret_value())
    now: float | None = None  # Unix time for token expiry; the clock when empty
    switches: ToolSwitches = field(default_factory=ToolSwitches.from_settings)
    limits: BudgetLimits = field(default_factory=BudgetLimits.from_settings)
    read: dict[str, ToolEnvelope] = field(default_factory=dict, compare=False, repr=False)


# ---- decide --------------------------------------------------------------


async def decide(action: Action, ctx: PolicyContext) -> Decision:
    """Judge one action. Returns every rule result that was evaluated.

    Recommendation rules run in order (R1, R9, R2, R3, R7) and stop at the first
    refusal. `Decision.allowed` is true when nothing refused; a `review` result
    is allowed but sends the plan to full review. The decision carries the
    version of the rule book that made it.
    """
    if action.type == "call_tool":
        # The kill switch first. A call that is switched off is not judged any further.
        switched_off = _tools_switched_off(action, ctx)
        results = (
            [switched_off] if switched_off.outcome == RuleOutcome.deny else [switched_off, _tool_scope(action, ctx)]
        )
    elif action.type == "bind_to_run":
        results = [_run_binding(action, ctx)]
    elif action.type == "spend_budget":
        results = [_run_budget(action, ctx)]
    elif action.type == "create_draft":
        results = [_checked_before_draft(action, ctx)]
    elif action.type == "release_draft":
        results = [_approval_token(action, ctx)]
    elif action.type == "create_meeting_invite":
        results = [await _no_outreach(action, ctx)]
    elif action.type == "propose_recommendation":
        results = await _recommendation(action, ctx)
    elif action.type == "approve_plan":
        results = [_full_review_approver(action, ctx)]
    else:  # pragma: no cover - the union is closed
        raise TypeError(f"unknown action: {action!r}")
    return Decision(
        allowed=all(r.outcome != RuleOutcome.deny for r in results),
        results=results,
        rulebook_version=ctx.rules.version,
    )


def _result(
    ctx: PolicyContext,
    rule_id: str,
    outcome: RuleOutcome,
    message: str,
    facts: dict[str, Any] | None = None,
    max_allowed: float | None = None,
) -> RuleResult:
    rule = ctx.rules.get(rule_id)
    return RuleResult(
        rule_id=rule.id,
        rule_version=rule.version,
        title=rule.title,
        outcome=outcome,
        message=message,
        facts=facts or {},
        max_allowed=max_allowed,
    )


class _Records:
    """Reads the customer's records for a decision, each at most once for the whole context.

    The first read of a record goes through the tool executor and is audited.
    A later decision made with the same context uses what was read, so one
    step does not read the same record many times.
    """

    def __init__(self, ctx: PolicyContext, household_id: str) -> None:
        if ctx.records is None:
            raise RuntimeError("this rule reads customer records: PolicyContext.records is required")
        self._ctx = ctx
        self._household_id = household_id

    async def _read(self, tool_name: str, arguments: dict[str, Any]) -> ToolEnvelope:
        key = f"{tool_name}:{sorted(arguments.items())}"
        if key not in self._ctx.read:
            assert self._ctx.records is not None
            self._ctx.read[key] = await self._ctx.records.call(tool_name, arguments, self._ctx.run)
        return self._ctx.read[key]

    async def profile(self) -> tuple[Profile, set[str]]:
        envelope = await self._read("profile.get_profile", {"household_id": self._household_id})
        return Profile.model_validate(envelope.data), {e.ref for e in envelope.evidence}

    async def accounts(self) -> tuple[AccountsData, set[str]]:
        envelope = await self._read("banking.get_accounts", {"household_id": self._household_id})
        return AccountsData.model_validate(envelope.data), {e.ref for e in envelope.evidence}

    async def cash_flow(self) -> tuple[CashFlowSummary, set[str]]:
        envelope = await self._read("banking.get_cash_flow_summary", {"household_id": self._household_id})
        return CashFlowSummary.model_validate(envelope.data), {e.ref for e in envelope.evidence}

    async def portfolio(self, portfolio_id: str) -> tuple[Portfolio, set[str]]:
        envelope = await self._read("products.get_portfolio", {"portfolio_id": portfolio_id})
        return Portfolio.model_validate(envelope.data), {e.ref for e in envelope.evidence}


def _known(refs: list[str], returned: set[str]) -> list[str]:
    """Only cite refs the gateway really returned."""
    return [ref for ref in refs if ref in returned]


async def customer_is_vulnerable(household_id: str, ctx: PolicyContext) -> bool:
    """Whether the customer record flags the customer as vulnerable, read through this context.

    The lane depends on this flag. It is read here, the way the rules read a
    record, so it is never taken from a copy saved earlier. The approve path
    asks with a new context, so it gets the record as it is now.
    """
    profile, _ = await _Records(ctx, household_id).profile()
    return profile.vulnerable_flag


# Kinds whose amount is money to move, so one is needed, and kinds that carry no amount at all.
AMOUNT_NEEDED = ("invest_cash", "reinvest_maturing_cd")
NO_AMOUNT = ("request_data", "schedule_review")
PORTFOLIO_NEEDED = ("invest_cash", "reinvest_maturing_cd")


async def _record_fresh(action: ProposeRecommendation, ctx: PolicyContext, records: _Records) -> RuleResult | None:
    max_age = ctx.rules.parameters(R1, RecordFreshParameters).max_age_days
    profile, refs = await records.profile()
    age = (ctx.as_of_date - profile.kyc_reviewed_on).days
    facts = {
        "kyc_reviewed_on": profile.kyc_reviewed_on.isoformat(),
        "as_of_date": ctx.as_of_date.isoformat(),
        "age_days": age,
        "max_age_days": max_age,
        "evidence_refs": _known([f"profile:kyc:{action.household_id}"], refs),
    }
    if age > max_age:
        return _result(
            ctx,
            R1,
            RuleOutcome.deny,
            f"The customer record was last reviewed on {profile.kyc_reviewed_on.isoformat()}, "
            f"{age} days ago. A record older than {max_age} days must be refreshed first. "
            "Only a request for updated details can be made.",
            facts,
        )
    return _result(
        ctx,
        R1,
        RuleOutcome.allow,
        f"The customer record was reviewed on {profile.kyc_reviewed_on.isoformat()}, {age} days ago.",
        facts,
    )


async def _amount_on_record(action: ProposeRecommendation, ctx: PolicyContext, records: _Records) -> RuleResult | None:
    """The amount has the right shape for the kind, and is not more than the records show.

    A reinvestment is held to the deposits that mature soon, and a held-away
    amount to the estimate from payments. Both are read here, from the bank's
    records. The cash-floor rule (R3) does the same for cash to invest.
    """
    hh, amount = action.household_id, action.amount
    facts: dict[str, Any] = {"kind": action.kind, "amount": amount}
    if action.kind in NO_AMOUNT:
        if amount is not None:
            return _result(
                ctx, R9, RuleOutcome.deny, "A recommendation of this kind carries no amount, but one was given.", facts
            )
        return _result(ctx, R9, RuleOutcome.allow, "This kind of recommendation carries no amount.", facts)
    if amount is None and action.kind in AMOUNT_NEEDED:
        return _result(ctx, R9, RuleOutcome.deny, "An amount above zero is needed.", facts)
    if amount is not None and (not math.isfinite(amount) or amount <= 0):
        return _result(ctx, R9, RuleOutcome.deny, "An amount must be above zero.", facts)

    if action.kind == "reinvest_maturing_cd":
        assert amount is not None
        window = ctx.rules.parameters(R9, AmountOnRecordParameters).maturity_window_days
        accounts, refs = await records.accounts()
        window_end = ctx.as_of_date + timedelta(days=window)
        maturing = [
            a
            for a in accounts.accounts
            if a.kind == "cd" and a.maturity_date and ctx.as_of_date <= a.maturity_date <= window_end
        ]
        total = round(sum(a.balance for a in maturing), 2)
        facts.update(
            {
                "maturity_window_days": window,
                "maturing_deposits": [
                    {"account_id": a.account_id, "balance": a.balance, "maturity_date": a.maturity_date.isoformat()}
                    for a in maturing
                    if a.maturity_date
                ],
                "maturing_total": total,
                "evidence_refs": _known([f"banking:account:{a.account_id}" for a in maturing], refs),
            }
        )
        if not maturing:
            return _result(
                ctx,
                R9,
                RuleOutcome.deny,
                f"No certificate of deposit matures within {window} days, so there is nothing to reinvest.",
                facts,
                0.0,
            )
        if amount > total + 0.005:
            return _result(
                ctx,
                R9,
                RuleOutcome.deny,
                f"{fmt_money(amount)} is more than the {fmt_money(total)} on deposit that matures within "
                f"{window} days. The most that can be reinvested is {fmt_money(total)}.",
                facts,
                total,
            )
        return _result(
            ctx,
            R9,
            RuleOutcome.allow,
            f"{fmt_money(amount)} is not more than the {fmt_money(total)} on deposit "
            f"that matures within {window} days.",
            facts,
            total,
        )

    if action.kind == "consolidate_held_away":
        cash_flow, refs = await records.cash_flow()
        estimate = round(cash_flow.estimated_held_away, 2)
        flows = sorted(cash_flow.external_investment_flows, key=lambda f: f.total, reverse=True)
        flow_refs = sorted(ref for ref in refs if ref.startswith(f"banking:external_flow:{hh}:"))
        facts.update(
            {
                "estimated_held_away": estimate,
                # Every firm the estimate is made of, the one that has received the most first.
                # The title is built from this, not from the model, so it names each firm.
                "counterparty": name_list([f.counterparty for f in flows]) if flows else None,
                "evidence_refs": _known([f"banking:cashflow:{hh}:held_away"], refs) + flow_refs,
            }
        )
        if not flows or estimate <= 0:
            return _result(
                ctx,
                R9,
                RuleOutcome.deny,
                "The records show no regular payments to outside investment firms, so there is nothing to consolidate.",
                facts,
                0.0,
            )
        if amount is not None and amount > estimate + 0.005:
            return _result(
                ctx,
                R9,
                RuleOutcome.deny,
                f"{fmt_money(amount)} is more than the {fmt_money(estimate)} that payments on record suggest is "
                "held outside the bank.",
                facts,
                estimate,
            )
        return _result(
            ctx,
            R9,
            RuleOutcome.allow,
            f"Payments on record suggest about {fmt_money(estimate)} is held outside the bank. "
            "That is an estimate, not a balance.",
            facts,
            estimate,
        )

    # invest_cash: the amount is above zero. The cash-floor rule compares it with the customer's cash.
    return _result(ctx, R9, RuleOutcome.allow, f"{fmt_money(amount)} is an amount above zero.", facts)


async def _shelf_and_suitability(
    action: ProposeRecommendation, ctx: PolicyContext, records: _Records
) -> RuleResult | None:
    if not action.portfolio_id:
        if action.kind in PORTFOLIO_NEEDED:
            return _result(
                ctx,
                R2,
                RuleOutcome.deny,
                "A portfolio from the approved shelf must be named for this kind of recommendation.",
                {"portfolio_id": None},
            )
        return None
    order = list(ctx.rules.parameters(R2, ShelfParameters).risk_order)
    try:
        portfolio, portfolio_refs = await records.portfolio(action.portfolio_id)
    except ToolCallError:
        return _result(
            ctx,
            R2,
            RuleOutcome.deny,
            f"{action.portfolio_id} is not a portfolio the bank offers.",
            {"portfolio_id": action.portfolio_id},
        )
    profile, profile_refs = await records.profile()
    facts = {
        "portfolio_id": portfolio.portfolio_id,
        "portfolio_name": portfolio.name,
        "portfolio_risk_band": portfolio.risk_band,
        "on_shelf": portfolio.on_shelf,
        "min_investment": portfolio.min_investment,
        "risk_tolerance": profile.risk_tolerance,
        "evidence_refs": _known(
            [f"products:portfolio:{portfolio.portfolio_id}", f"profile:risk:{action.household_id}"],
            portfolio_refs | profile_refs,
        ),
    }
    if not portfolio.on_shelf:
        return _result(
            ctx,
            R2,
            RuleOutcome.deny,
            f"{portfolio.name} ({portfolio.portfolio_id}) is not on the approved shelf.",
            facts,
        )
    if order.index(portfolio.risk_band) > order.index(profile.risk_tolerance):
        return _result(
            ctx,
            R2,
            RuleOutcome.deny,
            f"{portfolio.name} is a {portfolio.risk_band} portfolio. "
            f"The customer's risk tolerance on record is {profile.risk_tolerance}.",
            facts,
        )
    if action.kind in PORTFOLIO_NEEDED and action.amount is not None and action.amount < portfolio.min_investment:
        return _result(
            ctx,
            R2,
            RuleOutcome.deny,
            f"{portfolio.name} takes at least {fmt_money(portfolio.min_investment)}. "
            f"{fmt_money(action.amount)} is below that.",
            facts,
        )
    return _result(
        ctx,
        R2,
        RuleOutcome.allow,
        f"{portfolio.name} is on the shelf and within the customer's {profile.risk_tolerance} risk tolerance.",
        facts,
    )


async def _cash_floor(action: ProposeRecommendation, ctx: PolicyContext, records: _Records) -> RuleResult | None:
    params = ctx.rules.parameters(R3, CashFloorParameters)
    months, window_days, step = params.months_of_spending, params.commitment_window_days, params.round_down_to

    accounts, account_refs = await records.accounts()
    cash_flow, cash_flow_refs = await records.cash_flow()
    profile, profile_refs = await records.profile()

    window_end = ctx.as_of_date + timedelta(days=window_days)
    due = [c for c in profile.commitments if ctx.as_of_date <= c.due_date <= window_end]
    commitments_total = round(sum(c.amount for c in due), 2)
    spending_reserve = round(months * cash_flow.monthly_spending_avg, 2)
    floor = round(spending_reserve + commitments_total, 2)
    liquid = round(accounts.total_liquid_cash, 2)
    headroom = round(liquid - floor, 2)
    max_allowed = max(0.0, math.floor(headroom / step) * step)

    hh = action.household_id
    facts: dict[str, Any] = {
        "amount": action.amount,
        "liquid_cash": liquid,
        "monthly_spending": cash_flow.monthly_spending_avg,
        "months_of_spending": months,
        "spending_reserve": spending_reserve,
        "commitments_due": [{"label": c.label, "amount": c.amount, "due_date": c.due_date.isoformat()} for c in due],
        "commitments_total": commitments_total,
        "cash_floor": floor,
        "max_allowed": max_allowed,
        "evidence_refs": _known(
            [f"banking:totals:{hh}:liquid_cash", f"banking:cashflow:{hh}:spending"]
            + [f"profile:commitment:{c.commitment_id}" for c in due],
            account_refs | cash_flow_refs | profile_refs,
        ),
    }
    floor_text = f"{months} months of spending ({fmt_money(spending_reserve)})"
    if due:
        floor_text += f" plus {fmt_money(commitments_total)} of commitments due within 12 months"

    if action.amount is None or action.amount <= 0:
        return _result(ctx, R3, RuleOutcome.deny, "An amount above zero is needed to invest cash.", facts, max_allowed)
    cash_after = round(liquid - action.amount, 2)
    facts["cash_after"] = cash_after
    if cash_after < floor:
        return _result(
            ctx,
            R3,
            RuleOutcome.deny,
            f"Investing {fmt_money(action.amount)} would leave {fmt_money(cash_after)} in cash. "
            f"The floor is {fmt_money(floor)}: {floor_text}. "
            f"The most that can be invested is {fmt_money(max_allowed)}.",
            facts,
            max_allowed,
        )
    return _result(
        ctx,
        R3,
        RuleOutcome.allow,
        f"Investing {fmt_money(action.amount)} leaves {fmt_money(cash_after)} in cash, "
        f"above the floor of {fmt_money(floor)}: {floor_text}.",
        facts,
        max_allowed,
    )


async def _large_amount(action: ProposeRecommendation, ctx: PolicyContext, records: _Records) -> RuleResult | None:
    if action.amount is None:
        return None
    threshold = ctx.rules.parameters(R7, LargeAmountParameters).review_above
    facts = {"amount": action.amount, "review_above": threshold}
    if action.amount > threshold:
        return _result(
            ctx,
            R7,
            RuleOutcome.review,
            f"{fmt_money(action.amount)} is above {fmt_money(threshold)}, so this plan needs a full review.",
            facts,
        )
    return _result(
        ctx,
        R7,
        RuleOutcome.allow,
        f"{fmt_money(action.amount)} is not above the {fmt_money(threshold)} full-review threshold.",
        facts,
    )


# The recommendation rules, in the order they run. Which kinds a rule applies
# to is read from `applies_to` in rules.yaml, so the file and the code cannot
# disagree about it.
_RECOMMENDATION_RULES = (
    (R1, _record_fresh),
    (R9, _amount_on_record),
    (R2, _shelf_and_suitability),
    (R3, _cash_floor),
    (R7, _large_amount),
)


async def _recommendation(action: ProposeRecommendation, ctx: PolicyContext) -> list[RuleResult]:
    records = _Records(ctx, action.household_id)
    results: list[RuleResult] = []
    for rule_id, check in _RECOMMENDATION_RULES:
        if action.kind not in ctx.rules.get(rule_id).applies_to:
            continue
        result = await check(action, ctx, records)
        if result is None:  # the rule has nothing to judge in this action
            continue
        results.append(result)
        if result.outcome == RuleOutcome.deny:
            break
    return results


def _full_review_approver(action: ApprovePlan, ctx: PolicyContext) -> RuleResult:
    """Separation of duties: a plan in full review needs a supervisor's approval."""
    required = ctx.rules.parameters(R8, FullReviewApproverParameters).approver_role
    facts = {
        "plan_id": action.plan_id,
        "lane": action.lane.value,
        "approver_id": action.approver_id,
        "approver_role": action.approver_role,
        "required_role": required,
    }
    # The sentence names the person. There is no sign-in, so it says which role they are acting in.
    who = action.approver_name or action.approver_id
    if action.lane != Lane.full_review:
        return _result(
            ctx,
            R8,
            RuleOutcome.allow,
            f"This plan is not in full review, so {who}, {action.approver_role}, may approve it.",
            facts,
        )
    if required != "advisor" and action.approver_role != required:
        return _result(
            ctx,
            R8,
            RuleOutcome.deny,
            f"This plan is in full review. Only a {required} may approve it. "
            f"{who} is acting as {action.approver_role}.",
            facts,
        )
    return _result(
        ctx,
        R8,
        RuleOutcome.allow,
        f"This plan is in full review and {who} is acting as {action.approver_role}.",
        facts,
    )


async def _no_outreach(action: CreateMeetingInvite, ctx: PolicyContext) -> RuleResult:
    profile, refs = await _Records(ctx, action.household_id).profile()
    facts = {
        "marketing_opt_out": profile.consent.marketing_opt_out,
        "evidence_refs": _known([f"profile:consent:{action.household_id}"], refs),
    }
    if profile.consent.marketing_opt_out:
        return _result(
            ctx,
            R4,
            RuleOutcome.deny,
            "The customer has opted out of marketing contact. No meeting invitation may be drafted.",
            facts,
        )
    return _result(ctx, R4, RuleOutcome.allow, "The customer has not opted out of contact.", facts)


def _approval_token(action: ReleaseDraft, ctx: PolicyContext) -> RuleResult:
    # Imported here because approvals.py also uses decide() for advisor edits.
    from fullbook.governance.approvals import ApprovalTokenError, verify_approval_token

    facts: dict[str, Any] = {"draft_id": action.draft_id, "plan_id": action.plan_id, "version": action.version}
    if not action.approval_token:
        return _result(ctx, R5, RuleOutcome.deny, "No approval token. A person must approve first.", facts)
    if not action.plan_found:
        return _result(
            ctx,
            R5,
            RuleOutcome.deny,
            f"There is no stored plan {action.plan_id}, so there is no plan version to hold the approval token to.",
            facts,
        )
    try:
        claims = verify_approval_token(
            action.approval_token,
            ctx.signing_key,
            now=ctx.now if ctx.now is not None else time.time(),
            plan_id=action.plan_id,
            version=action.version,
            draft_id=action.draft_id,
        )
    except ApprovalTokenError as exc:
        return _result(ctx, R5, RuleOutcome.deny, f"The approval token is not valid: {exc}.", facts)
    facts.update(
        {
            "approver": claims.approver,
            "approver_role": claims.approver_role,
            "approval_id": claims.approval_id,
            "plan_id": claims.plan_id,
            "version": claims.version,
        }
    )
    return _result(
        ctx,
        R5,
        RuleOutcome.allow,
        f"{claims.approver} approved version {claims.version} of {claims.plan_id}.",
        facts,
    )


def _tool_scope(action: CallTool, ctx: PolicyContext) -> RuleResult:
    facts = {"agent": action.agent, "tool": action.tool_name}
    if ctx.scopes is None:
        # No scope table, no call. The rule fails closed.
        return _result(ctx, R6, RuleOutcome.deny, "There is no scope table, so no tool may be called.", facts)
    # One answer for a tool outside the caller's scope and for a tool that does not
    # exist. Two answers would let a caller map the catalogue by guessing names.
    if not ctx.scopes.knows(action.tool_name) or not ctx.scopes.allows(action.agent, action.tool_name):
        return _result(ctx, R6, RuleOutcome.deny, f"{action.agent} may not call {action.tool_name}.", facts)
    return _result(ctx, R6, RuleOutcome.allow, f"{action.agent} may call {action.tool_name}.", facts)


def _tools_switched_off(action: CallTool, ctx: PolicyContext) -> RuleResult:
    """The kill switch: all agent tool calls can be switched off, and so can single tools."""
    switches = ctx.switches
    facts = {
        "agent": action.agent,
        "tool": action.tool_name,
        "agent_tools_enabled": switches.agent_tools_enabled,
        "disabled_tools": sorted(switches.disabled_tools),
    }
    if action.tool_name in switches.disabled_tools:
        return _result(ctx, R11, RuleOutcome.deny, f"{action.tool_name} is switched off (DISABLED_TOOLS).", facts)
    if not switches.agent_tools_enabled and action.agent.startswith(AGENT_PREFIX):
        return _result(
            ctx, R11, RuleOutcome.deny, "Tool calls by agents are switched off (AGENT_TOOLS_ENABLED is false).", facts
        )
    return _result(ctx, R11, RuleOutcome.allow, f"{action.tool_name} is not switched off.", facts)


def _run_binding(action: BindToRun, ctx: PolicyContext) -> RuleResult:
    """A caller that works on one household may only touch the household and the plan of its run."""
    labels = {"household_id": "household", "plan_id": "plan"}
    facts = {
        "agent": action.agent,
        "tool": action.tool_name,
        "values": [value.model_dump() for value in action.values],
    }
    for value in action.values:
        label = labels[value.name]
        if value.of_run is None:
            return _result(
                ctx,
                R12,
                RuleOutcome.deny,
                f"{action.agent} called {action.tool_name}, which needs a {label}, in a run that has none.",
                facts,
            )
        if value.given is not None and value.given != value.of_run:
            return _result(
                ctx,
                R12,
                RuleOutcome.deny,
                f"This run is for {label} {value.of_run}. {action.agent} may not call {action.tool_name} "
                f"for {label} {value.given}.",
                facts,
            )
    return _result(ctx, R12, RuleOutcome.allow, f"{action.agent} called {action.tool_name} for its own run.", facts)


def budget_limit(what: str, ctx: PolicyContext) -> int:
    """The limit in force: the rule's number, lowered by the setting if one is set."""
    params = ctx.rules.parameters(R10, RunBudgetParameters)
    of_rule = params.max_tool_calls if what == "tool_call" else params.max_model_calls
    of_setting = ctx.limits.max_tool_calls if what == "tool_call" else ctx.limits.max_model_calls
    return min(of_rule, of_setting) if of_setting > 0 else of_rule


def _run_budget(action: SpendBudget, ctx: PolicyContext) -> RuleResult:
    limit = budget_limit(action.what, ctx)
    noun = "tool calls" if action.what == "tool_call" else "model calls"
    facts = {"agent": action.agent, "what": action.what, "used": action.used, "limit": limit}
    if action.used >= limit:
        return _result(
            ctx,
            R10,
            RuleOutcome.deny,
            f"This run has used its budget of {limit} {noun} for this household. The run is stopped.",
            facts,
        )
    return _result(ctx, R10, RuleOutcome.allow, f"{action.used + 1} of {limit} {noun} used.", facts)


def _checked_before_draft(action: CreateDraft, ctx: PolicyContext) -> RuleResult:
    """Only a plan whose sentences have passed the check step may be written into a draft."""
    facts = action.model_dump(exclude={"type"})
    if not action.plan_found:
        return _result(ctx, R13, RuleOutcome.deny, f"There is no stored plan {action.plan_id} to draft.", facts)
    if not action.plan_checked:
        return _result(
            ctx,
            R13,
            RuleOutcome.deny,
            f"Plan {action.plan_id} has not passed the check step, so no draft of it may be made.",
            facts,
        )
    if action.stored_version != action.version:
        return _result(
            ctx,
            R13,
            RuleOutcome.deny,
            f"The draft is for version {action.version} of {action.plan_id}, but the stored plan is "
            f"version {action.stored_version}.",
            facts,
        )
    return _result(
        ctx, R13, RuleOutcome.allow, f"Version {action.version} of {action.plan_id} has passed the check step.", facts
    )
