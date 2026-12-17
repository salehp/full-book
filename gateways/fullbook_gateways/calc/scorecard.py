"""The scorecard that ranks which households to plan first.

It is a plain points table, so every point can be explained. It stands in for
a deployed predictive model: a real model would sit behind the same tool and
return the same shape.
"""

from __future__ import annotations

from dataclasses import dataclass

from ..shapes import ReasonCode, Score
from ..text import money, plural

MODEL_VERSION = "scorecard-v1"

# Each factor: the most points it can give, and the size at which it gives them all.
OUTSIDE_FLOW_POINTS, OUTSIDE_FLOW_FULL_AT = 30.0, 3_000_00  # cents a month to outside firms
IDLE_CASH_POINTS, IDLE_CASH_FULL_AT = 30.0, 200_000_00  # cents of cash above the floor
MATURING_POINTS, MATURING_FULL_AT = 20.0, 100_000_00  # cents maturing within 60 days
LIFE_EVENT_POINTS_EACH, LIFE_EVENT_POINTS_MAX = 5.0, 10.0  # events in the last 12 months
RELATIONSHIP_POINTS_A_YEAR, RELATIONSHIP_POINTS_MAX = 0.5, 10.0

HIGH_FROM = 50.0
MEDIUM_FROM = 25.0


@dataclass(frozen=True)
class Features:
    """What the scorecard reads for one household. Money is in cents."""

    household_id: str
    monthly_outside_flow: int
    idle_cash: int  # liquid cash above six months of spending plus near commitments
    maturing_within_60_days: int
    life_events_last_12_months: int
    relationship_years: int


def _scaled(value: int, full_at: int, points: float) -> float:
    return round(min(1.0, max(0, value) / full_at) * points, 1)


def score_household(features: Features) -> Score:
    """Score 0 to 100. Only factors that add points are listed as reasons."""
    reasons = [
        ReasonCode(
            code="OUTSIDE_FLOWS",
            label=f"Sends {money(features.monthly_outside_flow)} a month to outside investment firms",
            contribution=_scaled(features.monthly_outside_flow, OUTSIDE_FLOW_FULL_AT, OUTSIDE_FLOW_POINTS),
        ),
        ReasonCode(
            code="IDLE_CASH",
            # The cash floor is six months of spending plus near commitments, so the label does not say "six-month".
            label=f"Holds {money(features.idle_cash)} in cash above the cash floor",
            contribution=_scaled(features.idle_cash, IDLE_CASH_FULL_AT, IDLE_CASH_POINTS),
        ),
        ReasonCode(
            code="MATURING_DEPOSIT",
            label=f"Has {money(features.maturing_within_60_days)} in deposits maturing within 60 days",
            contribution=_scaled(features.maturing_within_60_days, MATURING_FULL_AT, MATURING_POINTS),
        ),
        ReasonCode(
            code="LIFE_EVENT",
            label=f"{plural(features.life_events_last_12_months, 'life event')} in the last 12 months",
            contribution=min(LIFE_EVENT_POINTS_MAX, features.life_events_last_12_months * LIFE_EVENT_POINTS_EACH),
        ),
        ReasonCode(
            code="RELATIONSHIP",
            label=f"Customer for {plural(features.relationship_years, 'year')}",
            contribution=min(RELATIONSHIP_POINTS_MAX, features.relationship_years * RELATIONSHIP_POINTS_A_YEAR),
        ),
    ]
    reasons = sorted((r for r in reasons if r.contribution > 0), key=lambda r: -r.contribution)
    total = round(sum(r.contribution for r in reasons), 1)
    band = "high" if total >= HIGH_FROM else "medium" if total >= MEDIUM_FROM else "low"
    return Score(
        household_id=features.household_id,
        score=total,
        band=band,
        reason_codes=reasons,
        model_version=MODEL_VERSION,
    )
