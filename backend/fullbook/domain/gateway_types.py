"""Shapes of what the MCP gateways return.

This file is the contract between the gateways project and the backend.
The gateways do not import it (they are a separate project); they return JSON
with exactly these field names. The backend parses gateway payloads with it.

Every gateway tool returns a ToolEnvelope: the data, plus one Evidence item for
each fact a plan may cite. A plan statement may only cite refs that a tool
returned during the same run.
"""

from __future__ import annotations

from datetime import date, datetime
from typing import Any, Literal

from pydantic import BaseModel, Field

RiskBand = Literal["conservative", "balanced", "growth"]
AccountKind = Literal["checking", "savings", "cd", "brokerage", "retirement", "mortgage", "credit_card"]


class Evidence(BaseModel):
    """One citable fact. `ref` is stable: `<domain>:<kind>:<id>[:<field>]`."""

    ref: str
    label: str
    value: str
    source: str  # gateway domain: banking, profile, planning, products, scoring, drafts
    as_of: date | None = None


class ToolEnvelope(BaseModel):
    data: Any
    evidence: list[Evidence] = Field(default_factory=list)


# ---- banking -------------------------------------------------------------


class Account(BaseModel):
    account_id: str  # ACC-00012
    household_id: str  # HH-0007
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
    total_liquid_cash: float  # checking + savings
    total_deposits: float  # liquid cash + certificates of deposit
    total_investments_at_bank: float  # brokerage + retirement held at this bank
    total_liabilities: float


class ExternalFlow(BaseModel):
    """Money leaving regularly for an investment firm that is not this bank."""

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
    monthly_spending_avg: float  # positive number, excludes transfers to investment firms
    monthly_surplus_avg: float
    external_investment_flows: list[ExternalFlow]
    large_one_offs: list[OneOff]
    estimated_held_away: float  # sum of observed external flows; an inference, not a balance


class Transaction(BaseModel):
    transaction_id: str  # TX-0000123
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
    goal_id: str  # GOAL-0007-1
    kind: Literal["retirement", "education", "home", "legacy", "other"]
    label: str
    target_amount: float
    target_date: date
    priority: int  # 1 is highest


class Commitment(BaseModel):
    """A known large payment inside the next 12 months."""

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
    name: str  # "The Adeyemi-Clarke household"
    city: str
    segment: Literal["affluent", "mass_affluent"]
    advisor_id: str | None  # None means nobody covers this household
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
    portfolio_id: str  # MP-BAL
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
    year: int  # calendar year
    age: int  # age of the primary member
    liquid_cash: float
    invested: float
    total: float


class GoalResult(BaseModel):
    goal_id: str
    label: str
    probability_baseline: float  # 0..1, if nothing changes
    probability_proposed: float  # 0..1, with the proposed inputs


class Projection(BaseModel):
    projection_id: str  # PRJ-<hash of inputs>, same inputs give the same id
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
    score: float  # 0..100
    band: Literal["high", "medium", "low"]
    reason_codes: list[ReasonCode]
    model_version: str


# ---- drafts --------------------------------------------------------------


class Draft(BaseModel):
    draft_id: str  # DRF-...
    kind: Literal["plan", "meeting_invite"]
    plan_id: str
    version: int
    status: Literal["draft", "released"]
    title: str
    body_markdown: str
    created_at: datetime
    released_at: datetime | None = None
    released_by: str | None = None
