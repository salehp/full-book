"""The generated book, and the spec one household is built from.

Money is held in whole cents (integers) everywhere in the generator and the
stores, so sums are exact. It becomes dollars only when a tool answers.
"""

from __future__ import annotations

import hashlib
import json
from dataclasses import asdict, dataclass, field
from datetime import date

from ..shapes import Portfolio, Profile


@dataclass(frozen=True)
class AccountRow:
    account_id: str
    household_id: str
    kind: str
    name: str
    balance_cents: int  # liabilities are positive
    interest_rate: float | None
    maturity_date: date | None
    liquid: bool
    opened_on: date


@dataclass(frozen=True)
class TransactionRow:
    transaction_id: str
    household_id: str
    account_id: str
    date: date
    amount_cents: int  # negative is money out
    category: str
    counterparty: str
    description: str


@dataclass(frozen=True)
class Firm:
    """An investment firm that is not this bank. All of them are invented."""

    name: str
    kind: str  # brokerage, retirement_provider or robo_adviser


@dataclass(frozen=True)
class Book:
    seed: int
    as_of: date
    profiles: list[Profile]
    accounts: list[AccountRow]
    transactions: list[TransactionRow]
    portfolios: list[Portfolio]
    firms: list[Firm]

    def to_json(self) -> bytes:
        """A canonical dump. The same seed and date always give the same bytes."""
        doc = {
            "seed": self.seed,
            "as_of": self.as_of.isoformat(),
            "profiles": [p.model_dump(mode="json") for p in self.profiles],
            "accounts": [asdict(a) for a in self.accounts],
            "transactions": [asdict(t) for t in self.transactions],
            "portfolios": [p.model_dump(mode="json") for p in self.portfolios],
            "firms": [asdict(f) for f in self.firms],
        }
        return json.dumps(doc, sort_keys=True, separators=(",", ":"), default=str).encode("utf-8")

    def fingerprint(self) -> str:
        return hashlib.sha256(self.to_json()).hexdigest()


# ---- what a household is built from ---------------------------------------


@dataclass(frozen=True)
class MemberSpec:
    first_name: str
    age: int
    role: str  # primary, partner or dependent
    occupation: str | None = None
    monthly_pay_cents: int = 0  # 0 means no income


@dataclass(frozen=True)
class CdSpec:
    balance_cents: int
    maturity_date: date
    rate: float = 0.041


@dataclass(frozen=True)
class FlowSpec:
    """A monthly transfer to an outside firm, running up to the as-of date."""

    firm: str
    monthly_cents: int
    months: int = 24


@dataclass(frozen=True)
class OneOffSpec:
    months_ago: int
    amount_cents: int  # positive is money in
    category: str
    counterparty: str
    description: str


@dataclass(frozen=True)
class GoalSpec:
    kind: str
    label: str
    target_cents: int
    target_date: date


@dataclass(frozen=True)
class CommitmentSpec:
    label: str
    amount_cents: int
    due_date: date


@dataclass(frozen=True)
class LifeEventSpec:
    kind: str
    label: str
    date: date


@dataclass(frozen=True)
class HouseholdSpec:
    household_id: str
    surname: str
    city: str
    advisor_id: str | None
    relationship_since: date
    members: list[MemberSpec]
    risk_tolerance: str
    kyc_reviewed_on: date
    checking_cents: int
    savings_cents: int
    monthly_spending_cents: int
    # Hand-fixed households spend exactly the monthly figure in every month and
    # keep the same pay throughout, so the demo arithmetic is exact.
    exact: bool = False
    cds: list[CdSpec] = field(default_factory=list)
    brokerage_cents: int = 0
    retirement_cents: int = 0
    mortgage_cents: int = 0
    credit_card_cents: int = 0
    flows: list[FlowSpec] = field(default_factory=list)
    one_offs: list[OneOffSpec] = field(default_factory=list)
    goals: list[GoalSpec] = field(default_factory=list)
    commitments: list[CommitmentSpec] = field(default_factory=list)
    life_events: list[LifeEventSpec] = field(default_factory=list)
    marketing_opt_out: bool = False
    wealth_data_use: bool = True
    declared_external_assets_cents: int | None = None
    vulnerable_flag: bool = False
    last_contact_on: date | None = None
