"""Profile: who the household is, risk tolerance, goals, consent, date of last review. Read only."""

from __future__ import annotations

import sqlite3
from datetime import date
from pathlib import Path
from typing import Annotated

from fastmcp import FastMCP
from pydantic import Field

from ..shapes import Envelope, Evidence, HouseholdSummary, Profile
from ..storage import connect
from ..synth.model import Book
from ..text import long_date, money, to_cents
from .common import READ_ONLY, HouseholdId, NotFound, unknown

DOMAIN = "profile"


def fill(conn: sqlite3.Connection, book: Book) -> None:
    """One row per household. The profile itself is kept as a JSON document."""
    conn.execute(
        """
        CREATE TABLE profiles (
            household_id TEXT PRIMARY KEY,
            covered INTEGER NOT NULL,
            document TEXT NOT NULL
        )
        """
    )
    conn.executemany(
        "INSERT INTO profiles VALUES (?, ?, ?)",
        [(p.household_id, int(p.covered), p.model_dump_json()) for p in book.profiles],
    )


class ProfileStore:
    def __init__(self, path: Path) -> None:
        self.path = path

    def get(self, household_id: str) -> Profile:
        with connect(self.path) as conn:
            row = conn.execute("SELECT document FROM profiles WHERE household_id = ?", (household_id,)).fetchone()
        if row is None:
            raise NotFound(household_id)
        return Profile.model_validate_json(row["document"])

    def all(self, covered: bool | None = None) -> list[Profile]:
        sql = "SELECT document FROM profiles"
        args: tuple = ()
        if covered is not None:
            sql += " WHERE covered = ?"
            args = (int(covered),)
        with connect(self.path) as conn:
            rows = conn.execute(sql + " ORDER BY household_id", args).fetchall()
        return [Profile.model_validate_json(r["document"]) for r in rows]


def _evidence(profile: Profile, as_of: date) -> list[Evidence]:
    hh = profile.household_id
    days = (as_of - profile.kyc_reviewed_on).days
    covered = f"Covered by {profile.advisor_id}." if profile.advisor_id else "No advisor assigned."
    vulnerable = " Flagged as a vulnerable customer." if profile.vulnerable_flag else ""
    consent = profile.consent
    items = [
        Evidence(
            ref=f"profile:household:{hh}",
            label="Household",
            value=(
                f"{profile.name}, {profile.city}. Customer since {long_date(profile.relationship_since)}. "
                f"{covered}{vulnerable}"
            ),
            source=DOMAIN,
            as_of=as_of,
        ),
        Evidence(
            ref=f"profile:kyc:{hh}",
            label="Customer record last reviewed",
            value=f"{long_date(profile.kyc_reviewed_on)} ({days} days before {long_date(as_of)})",
            source=DOMAIN,
            as_of=profile.kyc_reviewed_on,
        ),
        Evidence(
            ref=f"profile:risk:{hh}",
            label="Risk tolerance on record",
            value=profile.risk_tolerance.capitalize(),
            source=DOMAIN,
            as_of=profile.kyc_reviewed_on,
        ),
        Evidence(
            ref=f"profile:consent:{hh}",
            label="Consent on record",
            value=(
                ("Opted out of marketing contact. " if consent.marketing_opt_out else "Marketing contact allowed. ")
                + (
                    "Use of data for wealth advice allowed."
                    if consent.wealth_data_use
                    else "Use of data for wealth advice not allowed."
                )
            ),
            source=DOMAIN,
            as_of=profile.kyc_reviewed_on,
        ),
    ]
    for goal in profile.goals:
        items.append(
            Evidence(
                ref=f"profile:goal:{goal.goal_id}",
                label=f"Goal: {goal.label}",
                value=(
                    f"{money(to_cents(goal.target_amount))} by {long_date(goal.target_date)} (priority {goal.priority})"
                ),
                source=DOMAIN,
                as_of=profile.kyc_reviewed_on,
            )
        )
    for commitment in profile.commitments:
        items.append(
            Evidence(
                ref=f"profile:commitment:{commitment.commitment_id}",
                label=f"Known payment: {commitment.label}",
                value=f"{money(to_cents(commitment.amount))} due {long_date(commitment.due_date)}",
                source=DOMAIN,
                as_of=profile.kyc_reviewed_on,
            )
        )
    for event in profile.life_events:
        items.append(
            Evidence(
                ref=f"profile:life_event:{event.event_id}",
                label=f"Life event: {event.label}",
                value=long_date(event.date),
                source=DOMAIN,
                as_of=event.date,
            )
        )
    return items


def build_server(store: ProfileStore, as_of: date) -> FastMCP:
    mcp = FastMCP(
        "Harbourline customer profile",
        instructions=(
            "Read-only customer records at a fictional bank: household members, risk tolerance, goals, "
            "known payments, life events, consent and the date the record was last reviewed. "
            "All data is generated."
        ),
    )

    @mcp.tool(annotations=READ_ONLY)
    def list_book(
        covered: Annotated[
            bool | None,
            Field(description="true for households with an advisor, false for households nobody covers, omit for all."),
        ] = None,
    ) -> Envelope[list[HouseholdSummary]]:
        """List the households in the book with city, segment and whether an advisor covers them."""
        summaries = [HouseholdSummary.model_validate(p.model_dump()) for p in store.all(covered)]
        return Envelope[list[HouseholdSummary]](data=summaries, evidence=[])

    @mcp.tool(annotations=READ_ONLY)
    def get_profile(household_id: HouseholdId) -> Envelope[Profile]:
        """Get a household's customer record: members, risk tolerance, goals, known payments, life events, consent and last review date."""
        try:
            profile = store.get(household_id)
        except NotFound:
            raise unknown("household", household_id, DOMAIN) from None
        return Envelope[Profile](data=profile, evidence=_evidence(profile, as_of))

    return mcp
