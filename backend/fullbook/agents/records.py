"""A household's records, read through the tool executor, and the facts worked out from them in code.

The model does no arithmetic. Sums, dates and the balance sheet are done here.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, timedelta

from fullbook.domain.gateway_types import Account, AccountsData, CashFlowSummary, Evidence, Profile, Score
from fullbook.domain.models import BalanceSheet, BalanceSheetLine
from fullbook.domain.runtime import RunContext
from fullbook.governance.policy import R3, CashFloorParameters, RuleBook
from fullbook.tools.executor import ActorTools

MATURITY_WINDOW_DAYS = 60


@dataclass(frozen=True)
class HouseholdRecords:
    profile: Profile
    accounts: AccountsData
    cash_flow: CashFlowSummary
    score: Score | None
    evidence: list[Evidence]  # every Evidence item the reads returned

    @property
    def household_id(self) -> str:
        return self.profile.household_id

    @property
    def refs(self) -> set[str]:
        return {e.ref for e in self.evidence}

    def known(self, *refs: str) -> list[str]:
        """Only the refs the gateways really returned."""
        have = self.refs
        return [ref for ref in refs if ref in have]

    def evidence_for(self, *refs: str) -> list[Evidence]:
        by_ref = {e.ref: e for e in self.evidence}
        return [by_ref[ref] for ref in refs if ref in by_ref]


async def read_household(
    tools: ActorTools, run: RunContext, household_id: str, with_score: bool = True
) -> HouseholdRecords:
    """Read profile, accounts, cash flow and (optionally) the score, as the actor `tools` belongs to."""
    evidence: list[Evidence] = []

    async def read(tool: str):
        envelope = await tools.call(tool, {"household_id": household_id}, run)
        evidence.extend(envelope.evidence)
        return envelope.data

    profile = Profile.model_validate(await read("profile.get_profile"))
    accounts = AccountsData.model_validate(await read("banking.get_accounts"))
    cash_flow = CashFlowSummary.model_validate(await read("banking.get_cash_flow_summary"))
    score = Score.model_validate(await read("scoring.score_household")) if with_score else None
    return HouseholdRecords(profile=profile, accounts=accounts, cash_flow=cash_flow, score=score, evidence=evidence)


def _plain(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def flow_ref(refs: set[str], household_id: str, counterparty: str) -> str | None:
    """The evidence ref for the regular payments to one outside firm, if the gateway returned it."""
    prefix = f"banking:external_flow:{household_id}:"
    for ref in sorted(refs):
        if ref.startswith(prefix) and _plain(ref[len(prefix) :]) == _plain(counterparty):
            return ref
    return None


def maturing_deposits(records: HouseholdRecords, as_of: date, days: int = MATURITY_WINDOW_DAYS) -> list[Account]:
    """Certificates of deposit that mature within `days` of `as_of`."""
    end = as_of + timedelta(days=days)
    return [
        a for a in records.accounts.accounts if a.kind == "cd" and a.maturity_date and as_of <= a.maturity_date <= end
    ]


def cash_above_floor(records: HouseholdRecords, as_of: date, rules: RuleBook) -> float:
    """Liquid cash above the cash floor, using the numbers of rule R3.

    This is for insight cards only. Whether an amount may be invested is
    decided by `decide()` in governance/policy.py, never here.
    """
    params = rules.parameters(R3, CashFloorParameters)
    window_end = as_of + timedelta(days=params.commitment_window_days)
    commitments = sum(c.amount for c in records.profile.commitments if as_of <= c.due_date <= window_end)
    floor = params.months_of_spending * records.cash_flow.monthly_spending_avg + commitments
    return round(records.accounts.total_liquid_cash - floor, 2)


def balance_sheet(records: HouseholdRecords) -> BalanceSheet:
    """What the household holds, each line with the records behind it.

    Money held at outside firms is an inference from payments the bank can see.
    It is marked as inferred and is never a balance.
    """
    hh, accounts, cash_flow = records.household_id, records.accounts, records.cash_flow
    lines = [
        BalanceSheetLine(
            label="Liquid cash (checking and savings)",
            amount=accounts.total_liquid_cash,
            refs=records.known(f"banking:totals:{hh}:liquid_cash"),
        )
    ]
    for account in accounts.accounts:
        if account.kind == "cd":
            matures = f", matures {account.maturity_date.isoformat()}" if account.maturity_date else ""
            lines.append(
                BalanceSheetLine(
                    label=f"{account.name}{matures}",
                    amount=account.balance,
                    refs=records.known(f"banking:account:{account.account_id}"),
                )
            )
    if accounts.total_investments_at_bank:
        lines.append(
            BalanceSheetLine(
                label="Investments at this bank",
                amount=accounts.total_investments_at_bank,
                refs=records.known(f"banking:totals:{hh}:investments_at_bank"),
            )
        )
    for flow in cash_flow.external_investment_flows:
        ref = flow_ref(records.refs, hh, flow.counterparty)
        lines.append(
            BalanceSheetLine(
                label=f"Held at {flow.counterparty} (estimate from payments)",
                amount=flow.total,
                refs=([ref] if ref else []) + records.known(f"banking:cashflow:{hh}:held_away"),
                inferred=True,
            )
        )
    if accounts.total_liabilities:
        lines.append(
            BalanceSheetLine(
                label="Liabilities",
                amount=accounts.total_liabilities,
                refs=records.known(f"banking:totals:{hh}:liabilities"),
            )
        )
    return BalanceSheet(
        liquid_cash=accounts.total_liquid_cash,
        deposits=accounts.total_deposits,
        investments_at_bank=accounts.total_investments_at_bank,
        estimated_held_away=cash_flow.estimated_held_away,
        liabilities=accounts.total_liabilities,
        lines=lines,
    )
