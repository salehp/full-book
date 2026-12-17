"""What the models are given and what they must return, besides tool calls.

- PlannerBrief: everything the gather step read, handed to the planner in its first message.
- CheckerReport, InsightText: the structured answers the checker and the insight model must give.
- InsightSignal: a signal found in code, which the insight model only puts into words.

The tools themselves are not here. Every tool, with its argument model and its
result model, is in the catalogue in `fullbook.tools`, and the schemas a model
is bound to are generated from it (`fullbook.tools.scopes.ScopeTable.model_tools`).
"""

from __future__ import annotations

from datetime import date as Date

from pydantic import BaseModel

from fullbook.domain.gateway_types import AccountsData, CashFlowSummary, Evidence, Profile, Score
from fullbook.domain.models import InsightKind


class PlannerBrief(BaseModel):
    """Everything the gather step read, handed to the planner in its first message."""

    household_id: str
    household_name: str
    as_of_date: Date
    accounts: AccountsData
    cash_flow: CashFlowSummary
    profile: Profile
    score: Score | None = None
    evidence: list[Evidence]  # every Evidence item the gather step received


# ---- checker and insight: structured output ------------------------------


class StatementVerdict(BaseModel):
    statement_id: str
    supported: bool
    reason: str


class CheckerReport(BaseModel):
    """The checker's verdict on each statement it was given."""

    verdicts: list[StatementVerdict]


class InsightSignal(BaseModel):
    """A signal found in code. The insight model only writes the words."""

    kind: InsightKind
    household_id: str
    household_name: str
    amount: float | None = None
    counterparty: str | None = None  # money_in_motion
    monthly_amount: float | None = None  # money_in_motion
    months: float | None = None  # months observed, or months of spending for idle_cash
    label: str | None = None  # account, event or commitment name
    date: Date | None = None  # maturity, review, event or due date
    days: int | None = None  # days until, or days since


class InsightText(BaseModel):
    """The words for one insight card."""

    headline: str
    detail: str
