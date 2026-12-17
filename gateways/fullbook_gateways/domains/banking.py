"""Banking: accounts, balances and 24 months of transactions. Read only."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path
from typing import Annotated, Any

from fastmcp import FastMCP
from pydantic import Field

from ..calc import cashflow
from ..shapes import (
    Account,
    AccountsData,
    CashFlowSummary,
    Envelope,
    Evidence,
    ExternalFlow,
    OneOff,
    Transaction,
)
from ..storage import connect
from ..synth.model import AccountRow, Book, TransactionRow
from ..text import dollars, long_date, money, percent, slug
from .common import READ_ONLY, HouseholdId, NotFound, unknown

DOMAIN = "banking"

FIRM_KIND_WORDS = {
    "brokerage": "outside brokerage",
    "retirement_provider": "outside retirement provider",
    "robo_adviser": "outside robo-adviser",
}


def fill(conn: sqlite3.Connection, book: Book) -> None:
    conn.executescript(
        """
        CREATE TABLE accounts (
            account_id TEXT PRIMARY KEY,
            household_id TEXT NOT NULL,
            kind TEXT NOT NULL,
            name TEXT NOT NULL,
            balance_cents INTEGER NOT NULL,
            interest_rate REAL,
            maturity_date TEXT,
            liquid INTEGER NOT NULL,
            opened_on TEXT NOT NULL
        );
        CREATE INDEX accounts_by_household ON accounts (household_id);
        CREATE TABLE transactions (
            transaction_id TEXT PRIMARY KEY,
            household_id TEXT NOT NULL,
            account_id TEXT NOT NULL REFERENCES accounts (account_id),
            date TEXT NOT NULL,
            amount_cents INTEGER NOT NULL,
            category TEXT NOT NULL,
            counterparty TEXT NOT NULL,
            description TEXT NOT NULL
        );
        CREATE INDEX transactions_by_household ON transactions (household_id, date);
        CREATE TABLE investment_firms (name TEXT PRIMARY KEY, kind TEXT NOT NULL);
        """
    )
    conn.executemany(
        "INSERT INTO accounts VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                a.account_id,
                a.household_id,
                a.kind,
                a.name,
                a.balance_cents,
                a.interest_rate,
                a.maturity_date.isoformat() if a.maturity_date else None,
                int(a.liquid),
                a.opened_on.isoformat(),
            )
            for a in book.accounts
        ],
    )
    conn.executemany(
        "INSERT INTO transactions VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                t.transaction_id,
                t.household_id,
                t.account_id,
                t.date.isoformat(),
                t.amount_cents,
                t.category,
                t.counterparty,
                t.description,
            )
            for t in book.transactions
        ],
    )
    conn.executemany("INSERT INTO investment_firms VALUES (?, ?)", [(f.name, f.kind) for f in book.firms])


class BankingStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def accounts(self, household_id: str) -> list[AccountRow]:
        with connect(self.path) as conn:
            rows = conn.execute(
                "SELECT * FROM accounts WHERE household_id = ? ORDER BY account_id", (household_id,)
            ).fetchall()
        if not rows:
            raise NotFound(household_id)
        return [
            AccountRow(
                account_id=r["account_id"],
                household_id=r["household_id"],
                kind=r["kind"],
                name=r["name"],
                balance_cents=r["balance_cents"],
                interest_rate=r["interest_rate"],
                maturity_date=date.fromisoformat(r["maturity_date"]) if r["maturity_date"] else None,
                liquid=bool(r["liquid"]),
                opened_on=date.fromisoformat(r["opened_on"]),
            )
            for r in rows
        ]

    def transactions(
        self,
        household_id: str,
        counterparty: str | None = None,
        category: str | None = None,
        limit: int | None = None,
    ) -> list[TransactionRow]:
        """Newest first. `counterparty` matches any part of the name, in any case."""
        self.accounts(household_id)  # raises NotFound for an unknown household
        sql = "SELECT * FROM transactions WHERE household_id = ?"
        args: list[Any] = [household_id]
        if counterparty:
            sql += " AND instr(lower(counterparty), lower(?)) > 0"
            args.append(counterparty.strip())
        if category:
            sql += " AND category = ?"
            args.append(category.strip().lower())
        sql += " ORDER BY date DESC, transaction_id DESC"
        if limit is not None:
            sql += " LIMIT ?"
            args.append(limit)
        with connect(self.path) as conn:
            rows = conn.execute(sql, args).fetchall()
        return [
            TransactionRow(
                transaction_id=r["transaction_id"],
                household_id=r["household_id"],
                account_id=r["account_id"],
                date=date.fromisoformat(r["date"]),
                amount_cents=r["amount_cents"],
                category=r["category"],
                counterparty=r["counterparty"],
                description=r["description"],
            )
            for r in rows
        ]

    def firm_kinds(self) -> dict[str, str]:
        with connect(self.path) as conn:
            return {r["name"]: r["kind"] for r in conn.execute("SELECT name, kind FROM investment_firms")}


def _account_evidence(account: AccountRow, as_of: date) -> Evidence:
    amount = money(account.balance_cents)
    if account.kind == "cd":
        value = f"{amount} at {percent(account.interest_rate or 0, 2)}, matures {long_date(account.maturity_date)}"
    elif account.kind in ("mortgage", "credit_card"):
        value = f"{amount} owed"
    else:
        value = amount
    return Evidence(
        ref=f"banking:account:{account.account_id}",
        label=f"{account.name} ({account.account_id})",
        value=value,
        source=DOMAIN,
        as_of=as_of,
    )


def _transaction_evidence(row: TransactionRow) -> Evidence:
    direction = "in from" if row.amount_cents >= 0 else "out to"
    return Evidence(
        ref=f"banking:transaction:{row.transaction_id}",
        label=f"{row.description} on {long_date(row.date)}",
        value=f"{money(abs(row.amount_cents))} {direction} {row.counterparty}",
        source=DOMAIN,
        as_of=row.date,
    )


def build_server(store: BankingStore, as_of: date) -> FastMCP:
    mcp = FastMCP(
        "Harbourline banking",
        instructions=(
            "Read-only view of a household's accounts and transactions at a fictional bank. "
            "All data is generated. Dates are relative to the as-of date, not the clock."
        ),
    )

    @mcp.tool(annotations=READ_ONLY)
    def get_accounts(household_id: HouseholdId) -> Envelope[AccountsData]:
        """List a household's accounts at the bank with balances and totals for liquid cash, deposits, investments and debts."""
        try:
            rows = store.accounts(household_id)
        except NotFound:
            raise unknown("household", household_id, DOMAIN) from None
        sums = cashflow.totals(rows)
        data = AccountsData(
            household_id=household_id,
            accounts=[
                Account(
                    account_id=a.account_id,
                    household_id=a.household_id,
                    kind=a.kind,
                    name=a.name,
                    balance=dollars(a.balance_cents),
                    interest_rate=a.interest_rate,
                    maturity_date=a.maturity_date,
                    liquid=a.liquid,
                    opened_on=a.opened_on,
                )
                for a in rows
            ],
            total_liquid_cash=dollars(sums.liquid_cash),
            total_deposits=dollars(sums.deposits),
            total_investments_at_bank=dollars(sums.investments_at_bank),
            total_liabilities=dollars(sums.liabilities),
        )
        prefix = f"banking:totals:{household_id}"
        evidence = [_account_evidence(a, as_of) for a in rows] + [
            Evidence(
                ref=f"{prefix}:liquid_cash",
                label="Liquid cash (checking and savings)",
                value=money(sums.liquid_cash),
                source=DOMAIN,
                as_of=as_of,
            ),
            Evidence(
                ref=f"{prefix}:deposits",
                label="Total deposits (liquid cash and certificates of deposit)",
                value=money(sums.deposits),
                source=DOMAIN,
                as_of=as_of,
            ),
            Evidence(
                ref=f"{prefix}:investments_at_bank",
                label="Investments held at this bank (brokerage and retirement accounts)",
                value=money(sums.investments_at_bank),
                source=DOMAIN,
                as_of=as_of,
            ),
            Evidence(
                ref=f"{prefix}:liabilities",
                label="Loans and card balances owed",
                value=money(sums.liabilities),
                source=DOMAIN,
                as_of=as_of,
            ),
        ]
        return Envelope[AccountsData](data=data, evidence=evidence)

    @mcp.tool(annotations=READ_ONLY)
    def get_cash_flow_summary(
        household_id: HouseholdId,
        months: Annotated[
            int, Field(description="How many months back from the as-of date to average over, 1 to 24.", ge=1, le=24)
        ] = 24,
    ) -> Envelope[CashFlowSummary]:
        """Summarise a household's monthly income, spending and surplus, regular transfers to outside investment firms, and large one-off items."""
        try:
            rows = store.transactions(household_id)
        except NotFound:
            raise unknown("household", household_id, DOMAIN) from None
        flow = cashflow.cash_flow(rows, store.firm_kinds(), as_of, months)
        data = CashFlowSummary(
            household_id=household_id,
            months=months,
            monthly_income_avg=dollars(flow.monthly_income),
            monthly_spending_avg=dollars(flow.monthly_spending),
            monthly_surplus_avg=dollars(flow.monthly_surplus),
            external_investment_flows=[
                ExternalFlow(
                    counterparty=f.counterparty,
                    kind=f.kind,
                    monthly_average=dollars(f.monthly_average),
                    months_observed=f.months_observed,
                    total=dollars(f.total),
                    first_seen=f.first_seen,
                    last_seen=f.last_seen,
                )
                for f in flow.flows
            ],
            large_one_offs=[
                OneOff(
                    transaction_id=t.transaction_id,
                    date=t.date,
                    amount=dollars(t.amount_cents),
                    category=t.category,
                    description=t.description,
                )
                for t in flow.one_offs
            ],
            estimated_held_away=dollars(flow.held_away),
        )
        span = f"last {months} months" if months > 1 else "last month"
        prefix = f"banking:cashflow:{household_id}"
        evidence = [
            Evidence(
                ref=f"{prefix}:income",
                label=f"Average monthly income, {span} (excludes one-off items)",
                value=f"{money(flow.monthly_income)} a month",
                source=DOMAIN,
                as_of=as_of,
            ),
            Evidence(
                ref=f"{prefix}:spending",
                label=f"Average monthly spending, {span} (excludes transfers to investment firms and one-off items)",
                value=f"{money(flow.monthly_spending)} a month",
                source=DOMAIN,
                as_of=as_of,
            ),
            Evidence(
                ref=f"{prefix}:surplus",
                label=f"Average monthly surplus, {span} (income less spending, before transfers to investment firms)",
                value=f"{money(flow.monthly_surplus)} a month",
                source=DOMAIN,
                as_of=as_of,
            ),
            Evidence(
                ref=f"{prefix}:held_away",
                label="Estimated money held at outside firms (inferred from transfers; not a balance)",
                value=f"{money(flow.held_away)} sent to outside investment firms in the {span}",
                source=DOMAIN,
                as_of=as_of,
            ),
        ]
        for f in flow.flows:
            how_often = (
                f"in each of the {span}" if f.months_observed == months else f"in {f.months_observed} of the {span}"
            )
            evidence.append(
                Evidence(
                    ref=f"banking:external_flow:{household_id}:{slug(f.counterparty)}",
                    label=f"Regular transfers to {f.counterparty} ({FIRM_KIND_WORDS.get(f.kind, 'outside firm')})",
                    value=f"{money(f.monthly_average)} a month {how_often}, {money(f.total)} in total",
                    source=DOMAIN,
                    as_of=f.last_seen,
                )
            )
        evidence.extend(_transaction_evidence(t) for t in flow.one_offs)
        return Envelope[CashFlowSummary](data=data, evidence=evidence)

    @mcp.tool(annotations=READ_ONLY)
    def list_transactions(
        household_id: HouseholdId,
        counterparty: Annotated[
            str | None,
            Field(description="Only transactions whose counterparty contains this text, for example Larkspur."),
        ] = None,
        category: Annotated[
            str | None,
            Field(
                description=(
                    "Only this category: salary, pension, housing, groceries, utilities, transport, insurance, "
                    "healthcare, dining_and_leisure, travel, shopping, investment_transfer, property_sale, "
                    "inheritance, business_sale."
                )
            ),
        ] = None,
        limit: Annotated[int, Field(description="Most rows to return, 1 to 200.", ge=1, le=200)] = 20,
    ) -> Envelope[list[Transaction]]:
        """List a household's transactions, newest first, with optional filters on counterparty and category."""
        try:
            rows = store.transactions(household_id, counterparty, category, limit)
        except NotFound:
            raise unknown("household", household_id, DOMAIN) from None
        data = [
            Transaction(
                transaction_id=t.transaction_id,
                account_id=t.account_id,
                date=t.date,
                amount=dollars(t.amount_cents),
                category=t.category,
                counterparty=t.counterparty,
                description=t.description,
            )
            for t in rows
        ]
        return Envelope[list[Transaction]](data=data, evidence=[_transaction_evidence(t) for t in rows])

    return mcp
