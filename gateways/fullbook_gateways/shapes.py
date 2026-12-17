"""Shapes of what the gateway tools return.

These mirror `backend/fullbook/domain/gateway_types.py` field for field. The
gateways are a separate project, so the shapes are repeated here instead of
imported. A test parses every tool result with the backend's file to catch
any drift, and the backend's conformance test compares each tool's published
output schema with its own catalogue.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Generic, Literal, TypeVar

from pydantic import BaseModel

RiskBand = Literal["conservative", "balanced", "growth"]
AccountKind = Literal["checking", "savings", "cd", "brokerage", "retirement", "mortgage", "credit_card"]


class Evidence(BaseModel):
    """One citable fact. `ref` is stable: `<domain>:<kind>:<id>[:<field>]`."""

    ref: str
    label: str
    value: str
    source: str
    as_of: date | None = None


T = TypeVar("T")


class Envelope(BaseModel, Generic[T]):  # noqa: UP046  the published schema names depend on this form
    """What every tool returns: the data, and the facts a plan may cite.

    A tool declares its return type as `Envelope[AccountsData]`, `Envelope[list[Transaction]]`
    and so on. FastMCP publishes that as the tool's output schema, so a client can
    see the shape of a result before it calls. The backend's tool catalogue holds
    the same shapes, and a test in the backend compares the two.
    """

    data: T
    evidence: list[Evidence]


# ---- banking -------------------------------------------------------------


class Account(BaseModel):
    account_id: str
    household_id: str
    kind: AccountKind
    name: str
    balance: float  # liabilities are positive numbers
    interest_rate: float | None = None
    maturity_date: date | None = None  # certificates of deposit only
    liquid: bool  # true for checking and savings
    opened_on: date


class AccountsData(BaseModel):
    household_id: str
    accounts: list[Account]
    total_liquid_cash: float
    total_deposits: float
    total_investments_at_bank: float
    total_liabilities: float


class ExternalFlow(BaseModel):
    counterparty: str
    kind: Literal["brokerage", "retirement_provider", "robo_adviser"]
    monthly_average: float
    months_observed: int
    total: float
    first_seen: date
    last_seen: date


class OneOff(BaseModel):
    transaction_id: str
    date: date
    amount: float  # negative is money out
    category: str
    description: str


class CashFlowSummary(BaseModel):
    household_id: str
    months: int
    monthly_income_avg: float
    monthly_spending_avg: float
    monthly_surplus_avg: float
    external_investment_flows: list[ExternalFlow]
    large_one_offs: list[OneOff]
    estimated_held_away: float


class Transaction(BaseModel):
    transaction_id: str
    account_id: str
    date: date
    amount: float  # negative is money out
    category: str
    counterparty: str
    description: str


# ---- profile -------------------------------------------------------------


class Person(BaseModel):
    name: str
    age: int
    role: Literal["primary", "partner", "dependent"]
    occupation: str | None = None


class Goal(BaseModel):
    goal_id: str
    kind: Literal["retirement", "education", "home", "legacy", "other"]
    label: str
    target_amount: float
    target_date: date
    priority: int  # 1 is highest


class Commitment(BaseModel):
    commitment_id: str
    label: str
    amount: float
    due_date: date


class LifeEvent(BaseModel):
    event_id: str
    kind: str
    label: str
    date: date


class Consent(BaseModel):
    marketing_opt_out: bool
    wealth_data_use: bool


class HouseholdSummary(BaseModel):
    household_id: str
    name: str
    city: str
    segment: Literal["affluent", "mass_affluent"]
    advisor_id: str | None
    covered: bool
    relationship_since: date


class Profile(HouseholdSummary):
    members: list[Person]
    risk_tolerance: RiskBand
    kyc_reviewed_on: date
    goals: list[Goal]
    commitments: list[Commitment]
    life_events: list[LifeEvent]
    consent: Consent
    declared_external_assets: float | None = None
    vulnerable_flag: bool = False
    last_contact_on: date | None = None


# ---- products ------------------------------------------------------------


class Portfolio(BaseModel):
    portfolio_id: str
    name: str
    risk_band: RiskBand
    expected_return: float  # 0.052 means 5.2% a year
    volatility: float
    fee_pct: float  # 0.0050 means 0.50% a year
    min_investment: float
    on_shelf: bool
    disclosures: list[str]


# ---- planning ------------------------------------------------------------


class ProjectionInputs(BaseModel):
    invest_amount: float
    portfolio_id: str | None
    monthly_contribution: float = 0
    years: int = 20


class ProjectionPoint(BaseModel):
    year: int
    age: int
    liquid_cash: float
    invested: float
    total: float


class GoalResult(BaseModel):
    goal_id: str
    label: str
    probability_baseline: float
    probability_proposed: float


class Projection(BaseModel):
    projection_id: str
    household_id: str
    inputs: ProjectionInputs
    baseline: list[ProjectionPoint]
    proposed: list[ProjectionPoint]
    goal_results: list[GoalResult]
    method: str
    seed: int


# ---- scoring -------------------------------------------------------------


class ReasonCode(BaseModel):
    code: str
    label: str
    contribution: float


class Score(BaseModel):
    household_id: str
    score: float
    band: Literal["high", "medium", "low"]
    reason_codes: list[ReasonCode]
    model_version: str


# ---- drafts --------------------------------------------------------------


class Draft(BaseModel):
    draft_id: str
    kind: Literal["plan", "meeting_invite"]
    plan_id: str
    version: int
    status: Literal["draft", "released"]
    title: str
    body_markdown: str
    created_at: datetime
    released_at: datetime | None = None
    released_by: str | None = None
