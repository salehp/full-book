"""Pure calculations over accounts and transactions. No storage, no framework.

The banking server uses these to answer tools. The seeding step uses the same
functions to write the planning and scoring snapshots, so every domain agrees
on the numbers.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, timedelta

from ..synth.model import AccountRow, TransactionRow
from ..synth.names import INCOME_CATEGORIES, ONE_OFF_CATEGORIES, SPENDING_CATEGORIES, TRANSFER_CATEGORY
from ..text import shift_months

FLOOR_MONTHS = 6  # months of spending to keep as liquid cash
MATURING_WINDOW_DAYS = 60


@dataclass(frozen=True)
class Totals:
    liquid_cash: int
    deposits: int
    investments_at_bank: int
    liabilities: int


@dataclass(frozen=True)
class Flow:
    counterparty: str
    kind: str
    total: int
    months_observed: int
    monthly_average: int
    first_seen: date
    last_seen: date


@dataclass(frozen=True)
class CashFlow:
    months: int
    monthly_income: int
    monthly_spending: int
    monthly_surplus: int  # income less spending, before transfers to outside firms
    flows: list[Flow]
    one_offs: list[TransactionRow]
    held_away: int  # sum of the observed outside transfers


def totals(accounts: Iterable[AccountRow]) -> Totals:
    """Sum balances in cents by the groups the contract names."""
    liquid = cds = investments = liabilities = 0
    for account in accounts:
        if account.kind in ("checking", "savings"):
            liquid += account.balance_cents
        elif account.kind == "cd":
            cds += account.balance_cents
        elif account.kind in ("brokerage", "retirement"):
            investments += account.balance_cents
        else:
            liabilities += account.balance_cents
    return Totals(liquid, liquid + cds, investments, liabilities)


def window_of(as_of: date, day: date) -> int:
    """Which monthly window a date falls in. 0 is the month ending on the as-of date."""
    window = (as_of.year - day.year) * 12 + (as_of.month - day.month)
    while day > shift_months(as_of, -window):
        window -= 1
    while day <= shift_months(as_of, -(window + 1)):
        window += 1
    return window


def cash_flow(transactions: Iterable[TransactionRow], firm_kinds: dict[str, str], as_of: date, months: int) -> CashFlow:
    """Monthly averages over the last `months` monthly windows ending on the as-of date.

    Spending leaves out transfers to investment firms and one-off items.
    Income leaves out one-off items.
    """
    start = shift_months(as_of, -months)
    income = spending = 0
    by_firm: dict[str, list[TransactionRow]] = {}
    one_offs: list[TransactionRow] = []
    for row in transactions:
        if not start < row.date <= as_of:
            continue
        if row.category in INCOME_CATEGORIES:
            income += row.amount_cents
        elif row.category in SPENDING_CATEGORIES:
            spending -= row.amount_cents
        elif row.category == TRANSFER_CATEGORY:
            by_firm.setdefault(row.counterparty, []).append(row)
        elif row.category in ONE_OFF_CATEGORIES:
            one_offs.append(row)

    flows: list[Flow] = []
    for firm in sorted(by_firm):
        rows = by_firm[firm]
        total = -sum(r.amount_cents for r in rows)
        observed = len({window_of(as_of, r.date) for r in rows})
        flows.append(
            Flow(
                counterparty=firm,
                kind=firm_kinds.get(firm, "brokerage"),
                total=total,
                months_observed=observed,
                monthly_average=round(total / observed),
                first_seen=min(r.date for r in rows),
                last_seen=max(r.date for r in rows),
            )
        )
    flows.sort(key=lambda f: (-f.total, f.counterparty))
    one_offs.sort(key=lambda r: (r.date, r.transaction_id), reverse=True)
    monthly_income = round(income / months)
    monthly_spending = round(spending / months)
    return CashFlow(
        months=months,
        monthly_income=monthly_income,
        monthly_spending=monthly_spending,
        monthly_surplus=monthly_income - monthly_spending,
        flows=flows,
        one_offs=one_offs,
        held_away=sum(f.total for f in flows),
    )


def commitments_due_within_year(commitments: Iterable[tuple[int, date]], as_of: date) -> int:
    """Cents of known payments due from the as-of date to 12 months after it."""
    end = shift_months(as_of, 12)
    return sum(amount for amount, due in commitments if as_of <= due <= end)


def cash_floor(monthly_spending: int, commitments_due: int) -> int:
    """Six months of spending plus commitments due within 12 months, in cents."""
    return FLOOR_MONTHS * monthly_spending + commitments_due


def maturing_soon(accounts: Iterable[AccountRow], as_of: date) -> int:
    """Cents in certificates of deposit that mature within 60 days of the as-of date."""
    end = as_of + timedelta(days=MATURING_WINDOW_DAYS)
    return sum(
        a.balance_cents
        for a in accounts
        if a.kind == "cd" and a.maturity_date is not None and as_of <= a.maturity_date <= end
    )
