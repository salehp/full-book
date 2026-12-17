"""The scorecard: every point is explained, and the total is the sum of its reasons."""

from __future__ import annotations

from conftest import call

from fullbook_gateways.calc.scorecard import Features, score_household

CODES = {"OUTSIDE_FLOWS", "IDLE_CASH", "MATURING_DEPOSIT", "LIFE_EVENT", "RELATIONSHIP"}


async def test_every_household_scores_between_0_and_100_and_reasons_add_up(servers):
    book = (await call(servers["profile"], "list_book"))["data"]
    bands = set()
    for household in book:
        data = (await call(servers["scoring"], "score_household", household_id=household["household_id"]))["data"]
        assert 0 <= data["score"] <= 100
        assert data["model_version"] == "scorecard-v1"
        assert {r["code"] for r in data["reason_codes"]} <= CODES
        assert all(r["contribution"] > 0 and r["label"] for r in data["reason_codes"])
        assert round(sum(r["contribution"] for r in data["reason_codes"]), 1) == data["score"]
        contributions = [r["contribution"] for r in data["reason_codes"]]
        assert contributions == sorted(contributions, reverse=True)
        bands.add(data["band"])
    assert bands == {"high", "medium", "low"}


async def test_hh_0007_reasons(servers):
    data = (await call(servers["scoring"], "score_household", household_id="HH-0007"))["data"]
    assert data["band"] == "high"
    assert {r["code"]: r["contribution"] for r in data["reason_codes"]} == {
        "OUTSIDE_FLOWS": 25.0,  # $2,500 of $3,000 a month, 30 points at most
        "MATURING_DEPOSIT": 17.0,  # $85,000 of $100,000, 20 points at most
        "IDLE_CASH": 16.1,  # $107,200 of $200,000, 30 points at most
        "RELATIONSHIP": 6.0,  # 12 years at half a point a year
        "LIFE_EVENT": 5.0,
    }
    assert data["reason_codes"][0]["label"] == "Sends $2,500 a month to outside investment firms"
    # $214,000 in cash less the cash floor of $106,800: six months of spending plus the $48,000 commitment.
    # So the figure is cash above the cash floor. It is not cash above six months of spending alone.
    idle = next(r for r in data["reason_codes"] if r["code"] == "IDLE_CASH")
    assert idle["label"] == "Holds $107,200 in cash above the cash floor"
    assert all("six-month" not in r["label"] for r in data["reason_codes"])


def test_scorecard_limits():
    nothing = score_household(Features("HH-X", 0, 0, 0, 0, 0))
    assert (nothing.score, nothing.band, nothing.reason_codes) == (0.0, "low", [])
    everything = score_household(Features("HH-X", 9_000_00, 900_000_00, 500_000_00, 5, 40))
    assert (everything.score, everything.band) == (100.0, "high")
