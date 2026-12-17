"""The app's own domain model. These are also the API response shapes.

No framework imports. The React types in web/src/api/types.ts mirror this file.
"""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field

from .gateway_types import (
    AccountsData,
    CashFlowSummary,
    Evidence,
    Profile,
    Projection,
    Score,
)

# ---- people and agents ---------------------------------------------------


class User(BaseModel):
    user_id: str  # "advisor-1", "supervisor-1" (seeded demo users)
    name: str
    role: Literal["advisor", "supervisor"]
    title: str


AgentId = Literal["agent:insight", "agent:planner", "agent:checker", "agent:ask", "system:policy", "system:release"]


class ModelInfo(BaseModel):
    provider: str  # "scripted", "anthropic", ...
    model: str
    scripted: bool


# ---- policy --------------------------------------------------------------


class RuleOutcome(StrEnum):
    allow = "allow"
    deny = "deny"
    review = "review"  # allowed, but forces the full-review lane


class RuleResult(BaseModel):
    rule_id: str  # "R3-cash-floor"
    rule_version: str
    title: str
    outcome: RuleOutcome
    message: str  # plain English, shown on screen
    facts: dict[str, Any] = Field(default_factory=dict)  # the numbers the rule used
    max_allowed: float | None = None  # for amount rules: the most that would pass


class Decision(BaseModel):
    allowed: bool
    results: list[RuleResult]
    # The version of the rule book that made this decision. It is written to
    # the audit log with every decision that is recorded there.
    rulebook_version: str | None = None

    @property
    def denials(self) -> list[RuleResult]:
        return [r for r in self.results if r.outcome == RuleOutcome.deny]


# ---- the plan ------------------------------------------------------------


class Statement(BaseModel):
    """One sentence of a plan. It must cite at least one evidence ref."""

    statement_id: str
    text: str
    refs: list[str]
    inferred: bool = False  # true when the agent inferred it; shown as "confirm with client"
    section: Literal["summary", "finding", "rationale", "question"]


class DroppedStatement(BaseModel):
    statement: Statement
    reason: str  # "no evidence cited", "cites a record this run never read", ...


RecommendationKind = Literal[
    "invest_cash", "reinvest_maturing_cd", "consolidate_held_away", "request_data", "schedule_review"
]


class Recommendation(BaseModel):
    recommendation_id: str
    kind: RecommendationKind
    title: str
    amount: float | None = None
    portfolio_id: str | None = None
    portfolio_name: str | None = None
    rationale: list[Statement]
    rule_results: list[RuleResult]  # the passing check behind the accepted version
    denied_attempts: list[RuleResult] = Field(default_factory=list)  # earlier refusals
    edited_by: str | None = None


class BalanceSheetLine(BaseModel):
    label: str
    amount: float
    refs: list[str]
    inferred: bool = False


class BalanceSheet(BaseModel):
    liquid_cash: float
    deposits: float
    investments_at_bank: float
    estimated_held_away: float
    liabilities: float
    lines: list[BalanceSheetLine]


class CheckerVerdict(BaseModel):
    """The result of the check step: the code checks, then the checker model.

    `passed` is true only when nothing was dropped and the checker model
    confirmed every statement it was shown. A statement the checker model gave
    no verdict on counts as not confirmed, and is dropped.
    """

    passed: bool
    statements_checked: int
    statements_dropped: int  # every statement removed, the unconfirmed ones included
    statements_unconfirmed: int = 0  # removed because the checker model gave no verdict
    notes: list[str]


class PlanStatus(StrEnum):
    drafting = "drafting"
    ready = "ready"  # waiting for the advisor
    needs_data = "needs_data"  # only a data request could be made
    held = "held"  # prepared, but outreach is not allowed
    approved = "approved"
    released = "released"
    rejected = "rejected"
    failed = "failed"


class Lane(StrEnum):
    fast = "fast"
    full_review = "full_review"
    data_request = "data_request"
    hold = "hold"


class Edit(BaseModel):
    recommendation_id: str
    field: Literal["amount", "portfolio_id", "remove"]
    old: Any = None
    new: Any = None


class Approval(BaseModel):
    approval_id: str
    plan_id: str
    version: int  # the plan version this decision is for; with edits, the edited version
    approver: User  # who decided: the id and the role are part of the record
    decision: Literal["approved", "rejected"]
    reason: str | None = None
    review_seconds: int  # reported by the browser, not measured by the service
    edits: list[Edit] = Field(default_factory=list)
    # What the person had on screen when they approved. The approve request
    # must name the stored plan version and its drafts, or it is refused.
    reviewed_version: int | None = None
    reviewed_draft_ids: list[str] = Field(default_factory=list)
    # The policy decision that allowed this person to approve (rule R8).
    rule_results: list[RuleResult] = Field(default_factory=list)
    rulebook_version: str | None = None
    created_at: datetime


class Plan(BaseModel):
    plan_id: str  # PLAN-<household number>-<n>
    household_id: str
    household_name: str
    run_id: str
    version: int = 1
    status: PlanStatus
    lane: Lane
    lane_reasons: list[str] = Field(default_factory=list)
    headline: str  # one line for the queue
    summary: list[Statement] = Field(default_factory=list)
    balance_sheet: BalanceSheet | None = None
    findings: list[Statement] = Field(default_factory=list)
    recommendations: list[Recommendation] = Field(default_factory=list)
    open_questions: list[Statement] = Field(default_factory=list)
    projection: Projection | None = None
    dropped_statements: list[DroppedStatement] = Field(default_factory=list)  # by the evidence check only
    # Sentences taken out at approval because the advisor edited the recommendation
    # they were written for. The evidence check did not drop them, so they are kept apart.
    removed_after_edit: list[DroppedStatement] = Field(default_factory=list)
    checker: CheckerVerdict | None = None
    score: Score | None = None
    model: ModelInfo
    draft_id: str | None = None
    invite_draft_id: str | None = None
    approval: Approval | None = None
    created_at: datetime
    updated_at: datetime


class PlanDetail(BaseModel):
    plan: Plan
    evidence: dict[str, Evidence]  # every ref the plan cites, resolved
    profile: Profile
    insights: list[Insight] = Field(default_factory=list)


class QueueItem(BaseModel):
    plan_id: str
    household_id: str
    household_name: str
    city: str
    status: PlanStatus
    lane: Lane
    headline: str
    why: str  # the insight that put this household in the queue
    insight_kinds: list[str]
    score: float
    amount: float | None  # largest recommended amount
    denials: int  # policy refusals the agent had to re-plan around
    open_questions: int
    created_at: datetime
    live_run: bool = False  # true when a person started the run; false for the overnight job


# ---- insights ------------------------------------------------------------

InsightKind = Literal[
    "money_in_motion", "maturing_deposit", "idle_cash", "stale_record", "life_event", "upcoming_commitment"
]


class Insight(BaseModel):
    insight_id: str
    household_id: str
    household_name: str
    kind: InsightKind
    headline: str
    detail: str
    amount: float | None = None
    evidence: list[Evidence]
    score: float
    plan_id: str | None = None
    created_at: datetime


# ---- audit and runs ------------------------------------------------------


class AuditEvent(BaseModel):
    event_id: int
    ts: datetime
    run_id: str
    plan_id: str | None = None
    household_id: str | None = None
    actor: str  # an AgentId or "user:<user_id>"
    user_id: str | None = None  # the person whose action this row belongs to, if a person started it
    kind: str  # see docs/architecture/contracts.md, "Audit event kinds"
    title: str  # plain English, shown in the timeline
    payload: dict[str, Any] = Field(default_factory=dict)
    duration_ms: int | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost_usd: float | None = None


class AuditFilters(BaseModel):
    """Every actor and every kind in the whole audit trail, for the filter lists of the audit screen."""

    actors: list[str]
    kinds: list[str]


class RunInfo(BaseModel):
    run_id: str
    kind: Literal["plan", "ask", "insight"]
    plan_id: str | None = None
    household_id: str | None = None
    status: Literal["running", "waiting_approval", "completed", "failed"]
    mode: Literal["live", "scripted"]
    started_at: datetime
    finished_at: datetime | None = None
    started_by: str | None = None  # the user who started the run; empty for the overnight job


# ---- ask -----------------------------------------------------------------


class AskRequest(BaseModel):
    question: str
    household_id: str | None = None
    plan_id: str | None = None
    thread_id: str | None = None


class AskAnswer(BaseModel):
    answer_id: str
    thread_id: str
    run_id: str
    question: str
    answer_markdown: str  # cites evidence inline as [1], [2] matching `citations` order
    citations: list[Evidence]
    follow_ups: list[str]
    model: ModelInfo
    created_at: datetime
    # What the agent did to answer. Both lists are read from the run's audit
    # rows and the graph's state, not from anything the model says about itself.
    tools_used: list[str] = Field(default_factory=list)  # catalogue names, in the order they were called
    tools_found: list[str] = Field(default_factory=list)  # tools it looked up and was then given


# ---- review and approval -------------------------------------------------


class EditValidationRequest(BaseModel):
    edits: list[Edit]


class EditValidationResponse(BaseModel):
    allowed: bool
    results: list[RuleResult]


class ApproveRequest(BaseModel):
    """An approval is for exactly what was on screen.

    `plan_version` and `draft_ids` are the version and the draft ids of the
    plan as the browser showed it. If the stored plan differs, the approval is
    refused with 409 and nothing is released.
    """

    plan_version: int
    draft_ids: list[str]
    reason: str | None = None
    edits: list[Edit] = Field(default_factory=list)
    review_seconds: int = 0  # reported by the browser, not measured by the service
    opened_refs: list[str] = Field(default_factory=list)  # evidence the advisor opened


class RejectRequest(BaseModel):
    reason: str
    review_seconds: int = 0


# ---- household, controls, metrics ---------------------------------------


class PlanSummary(BaseModel):
    """One plan of a household, as the household screen lists it."""

    plan_id: str
    status: PlanStatus
    lane: Lane
    headline: str
    version: int
    created_at: datetime
    decided_at: datetime | None = None  # when it was approved or rejected


class HouseholdView(BaseModel):
    profile: Profile
    accounts: AccountsData
    cash_flow: CashFlowSummary
    score: Score
    insights: list[Insight]
    plan_id: str | None = None  # the plan the queue shows for this household
    plans: list[PlanSummary] = Field(default_factory=list)  # every plan of the household, newest first


class RuleInfo(BaseModel):
    rule_id: str
    version: str
    title: str
    description: str
    applies_to: list[str]
    parameters: dict[str, Any]


class ToolInfo(BaseModel):
    """One entry of the tool catalogue, as the Controls screen shows it."""

    name: str  # "banking.get_accounts"
    gateway: str  # the MCP server that runs it, or "local" for code inside the app
    description: str
    writes: bool
    needs_approval_token: bool = False
    local: bool = False  # true for a tool that runs inside the app, not on a gateway
    effect: Literal["read", "run", "write"] = "read"  # "run" changes only the run's own working plan
    model_name: str = ""  # the name a model calls it by
    binds: list[str] = Field(default_factory=list)  # values taken from the run: household_id, plan_id
    guards: list[str] = Field(default_factory=list)  # the rule ids that must pass before the tool runs
    timeout_seconds: float | None = None  # per call; empty for a local tool
    retry_safe: bool = False  # whether the transport may try the call a second time


class AgentScope(BaseModel):
    agent: str
    purpose: str
    tools: list[str]  # catalogue names this caller may use
    can_write: bool
    whole_book: bool = False  # false: only the household and plan of its own run
    model_tools: list[str] = Field(default_factory=list)  # what a model in this role is always bound to
    discovers: bool = False  # true when the model is given the two discovery tools


class RunLimits(BaseModel):
    """The kill switch (rule R11) and the run budget (rule R10) as they are in force right now."""

    agent_tools_enabled: bool  # false: every tool call by an agent is refused
    disabled_tools: list[str]  # tools that nobody may call
    max_tool_calls: int  # for one household in one run: the rule's number, or a lower one from a setting
    max_model_calls: int


class ControlsView(BaseModel):
    rules: list[RuleInfo]
    agents: list[AgentScope]
    tools: list[ToolInfo]
    absent_capabilities: list[str]  # "Place a trade", "Send to a customer", ...
    limits: RunLimits


class Metrics(BaseModel):
    households_in_book: int
    households_uncovered: int
    plans_prepared: int
    awaiting_review: int
    approved: int
    median_review_seconds: int | None
    edit_rate: float | None  # share of approved plans the advisor edited
    policy_denials: int
    statements_dropped: int


class SystemStatus(BaseModel):
    model: ModelInfo
    live_runs_available: bool  # false when no model key is configured
    as_of_date: str
    bank_name: str
    user: User


PlanDetail.model_rebuild()
