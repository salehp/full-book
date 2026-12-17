"""Scoring: a transparent scorecard that ranks which households to plan first. Read only.

It stands in for a deployed predictive model. The features it reads are a
snapshot written at seed time into the scoring domain's own file, the way a
feature store would be filled by a nightly job.
"""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path

from fastmcp import FastMCP

from ..calc import cashflow
from ..calc.scorecard import MODEL_VERSION, Features, score_household
from ..shapes import Envelope, Evidence, Score
from ..storage import connect
from ..synth.model import Book
from ..text import shift_months, to_cents
from .common import READ_ONLY, HouseholdId, NotFound, unknown

DOMAIN = "scoring"


def features_for(book: Book) -> list[Features]:
    """Work out the scorecard's inputs for every household in the book."""
    firm_kinds = {f.name: f.kind for f in book.firms}
    year_ago = shift_months(book.as_of, -12)
    out: list[Features] = []
    for profile in book.profiles:
        hh = profile.household_id
        accounts = [a for a in book.accounts if a.household_id == hh]
        flow = cashflow.cash_flow(
            (t for t in book.transactions if t.household_id == hh), firm_kinds, book.as_of, months=24
        )
        due = cashflow.commitments_due_within_year(
            ((to_cents(c.amount), c.due_date) for c in profile.commitments), book.as_of
        )
        floor = cashflow.cash_floor(flow.monthly_spending, due)
        since = profile.relationship_since
        years = book.as_of.year - since.year - ((book.as_of.month, book.as_of.day) < (since.month, since.day))
        out.append(
            Features(
                household_id=hh,
                monthly_outside_flow=sum(f.monthly_average for f in flow.flows),
                idle_cash=max(0, cashflow.totals(accounts).liquid_cash - floor),
                maturing_within_60_days=cashflow.maturing_soon(accounts, book.as_of),
                life_events_last_12_months=sum(1 for e in profile.life_events if year_ago < e.date <= book.as_of),
                relationship_years=max(0, years),
            )
        )
    return out


def fill(conn: sqlite3.Connection, book: Book) -> None:
    conn.execute(
        """
        CREATE TABLE features (
            household_id TEXT PRIMARY KEY,
            monthly_outside_flow_cents INTEGER NOT NULL,
            idle_cash_cents INTEGER NOT NULL,
            maturing_within_60_days_cents INTEGER NOT NULL,
            life_events_last_12_months INTEGER NOT NULL,
            relationship_years INTEGER NOT NULL
        )
        """
    )
    conn.executemany(
        "INSERT INTO features VALUES (?, ?, ?, ?, ?, ?)",
        [
            (
                f.household_id,
                f.monthly_outside_flow,
                f.idle_cash,
                f.maturing_within_60_days,
                f.life_events_last_12_months,
                f.relationship_years,
            )
            for f in features_for(book)
        ],
    )


class ScoringStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def features(self, household_id: str) -> Features:
        with connect(self.path) as conn:
            row = conn.execute("SELECT * FROM features WHERE household_id = ?", (household_id,)).fetchone()
        if row is None:
            raise NotFound(household_id)
        return Features(
            household_id=row["household_id"],
            monthly_outside_flow=row["monthly_outside_flow_cents"],
            idle_cash=row["idle_cash_cents"],
            maturing_within_60_days=row["maturing_within_60_days_cents"],
            life_events_last_12_months=row["life_events_last_12_months"],
            relationship_years=row["relationship_years"],
        )


def _evidence(score: Score, as_of: date) -> Evidence:
    reasons = "; ".join(f"{r.label} (+{r.contribution:g})" for r in score.reason_codes)
    return Evidence(
        ref=f"scoring:score:{score.household_id}",
        label=f"Priority score ({score.model_version})",
        value=f"{score.score:g} of 100, {score.band}. {reasons or 'No factor added points'}.",
        source=DOMAIN,
        as_of=as_of,
    )


def build_server(store: ScoringStore, as_of: date) -> FastMCP:
    mcp = FastMCP(
        "Harbourline household scoring",
        instructions=(
            f"A transparent scorecard ({MODEL_VERSION}) that ranks which households to plan first. "
            "It stands in for a deployed predictive model. Points come from money leaving for outside "
            "firms, cash above the cash floor, deposits maturing within 60 days, recent life events "
            "and the length of the relationship. It ranks; it does not decide anything about a customer."
        ),
    )

    @mcp.tool(name="score_household", annotations=READ_ONLY)
    def score_household_tool(household_id: HouseholdId) -> Envelope[Score]:
        """Score a household from 0 to 100 for planning priority, with the reason codes and the points each one added."""
        try:
            features = store.features(household_id)
        except NotFound:
            raise unknown("household", household_id, DOMAIN) from None
        score = score_household(features)
        return Envelope[Score](data=score, evidence=[_evidence(score, as_of)])

    return mcp
