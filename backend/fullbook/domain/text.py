"""Plain-English wording shared by the policy, the audit log and the scripted model.

Every recommendation title and every plan headline is built here, in code, from
fields the policy has checked. No title or headline written by a model is shown.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol


def fmt_money(amount: float | int | None) -> str:
    """$105,000 for whole dollars, $1,234.50 otherwise."""
    if amount is None:
        return "an unstated amount"
    if abs(amount - round(amount)) < 0.005:
        return f"${round(amount):,}"
    return f"${amount:,.2f}"


def name_list(names: Sequence[str]) -> str:
    """ "A", "A and B", "A, B and C"."""
    names = [n for n in names if n]
    if len(names) <= 1:
        return "".join(names)
    return f"{', '.join(names[:-1])} and {names[-1]}"


REQUEST_DATA_TITLE = "Ask the customer to confirm their details before any advice"
SCHEDULE_REVIEW_TITLE = "Schedule a review conversation with the customer"
STALE_RECORD_HEADLINE = "Customer record is out of date: ask for updated details before any advice"
NOTHING_PASSED_HEADLINE = "No change recommended: nothing passed the bank's rules"


def recommendation_title(
    kind: str, amount: float | None, portfolio_name: str | None, counterparty: str | None = None
) -> str:
    """The title for a recommendation of any of the five kinds.

    `portfolio_name` and `counterparty` come from the records the policy read,
    and `amount` is the amount the policy checked. The model's own title is
    never used. `counterparty` names every outside firm the amount is spread
    over ("A and B"), so the title never puts the whole sum on one of them.
    """
    where = f" in {portfolio_name}" if portfolio_name else ""
    if kind == "invest_cash":
        return f"Invest {fmt_money(amount)}{where}"
    if kind == "reinvest_maturing_cd":
        return f"Reinvest the maturing {fmt_money(amount)} deposit{where}"
    if kind == "consolidate_held_away":
        firm = counterparty or "outside firms"
        return f"Discuss bringing the money held at {firm} to the bank"
    if kind == "request_data":
        return REQUEST_DATA_TITLE
    if kind == "schedule_review":
        return SCHEDULE_REVIEW_TITLE
    raise ValueError(f"unknown recommendation kind: {kind}")


class _Line(Protocol):
    """What the headline needs from a recommendation. Read only, so a stricter type fits."""

    @property
    def kind(self) -> str: ...

    @property
    def title(self) -> str: ...

    @property
    def amount(self) -> float | None: ...


def plan_headline(recommendations: Sequence[_Line]) -> str:
    """The one line shown in the queue, built from the accepted recommendations."""
    if not recommendations:
        return NOTHING_PASSED_HEADLINE
    if any(r.kind == "request_data" for r in recommendations):
        return STALE_RECORD_HEADLINE
    first = recommendations[0]
    headline = first.title
    if first.kind == "invest_cash":
        deposit = next((r for r in recommendations if r.kind == "reinvest_maturing_cd"), None)
        if deposit is not None:
            headline += f"; reinvest a maturing {fmt_money(deposit.amount)} deposit"
    return headline
