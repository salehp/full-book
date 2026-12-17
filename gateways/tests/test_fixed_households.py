"""The hand-fixed households, read through the tools. The demo arithmetic depends on these."""

from __future__ import annotations

from datetime import date

import pytest
from conftest import AS_OF, call

from fullbook_gateways.calc.cashflow import window_of


async def facts(servers, household_id: str) -> dict:
    accounts = (await call(servers["banking"], "get_accounts", household_id=household_id))["data"]
    cash_flow = (await call(servers["banking"], "get_cash_flow_summary", household_id=household_id))["data"]
    profile = (await call(servers["profile"], "get_profile", household_id=household_id))["data"]
    floor = 6 * cash_flow["monthly_spending_avg"] + sum(c["amount"] for c in profile["commitments"])
    return {
        "accounts": accounts,
        "cash_flow": cash_flow,
        "profile": profile,
        "floor": floor,
        "max_allowed": (accounts["total_liquid_cash"] - floor) // 100 * 100,
    }


# household, liquid cash, monthly spending, commitments due in 12 months, record reviewed, risk, opt-out, advisor
EXPECTED = [
    ("HH-0007", 214_000.00, 9_800.00, 48_000.00, "2026-07-08", "balanced", False, None),
    ("HH-0019", 160_000.00, 6_000.00, 0.00, "2025-06-02", "balanced", False, None),
    ("HH-0023", 245_000.00, 8_400.00, 0.00, "2026-03-18", "balanced", True, None),
    ("HH-0031", 130_000.00, 5_200.00, 0.00, "2026-05-21", "conservative", False, None),
    ("HH-0042", 690_000.00, 12_500.00, 0.00, "2026-08-27", "growth", False, None),
    ("HH-0055", 96_000.00, 7_100.00, 0.00, "2026-09-10", "balanced", False, "advisor-1"),
]


@pytest.mark.parametrize("household_id,liquid,spending,commitments,reviewed,risk,opt_out,advisor", EXPECTED)
async def test_fixed_household_numbers_are_exact(
    servers, household_id, liquid, spending, commitments, reviewed, risk, opt_out, advisor
):
    f = await facts(servers, household_id)
    assert f["accounts"]["total_liquid_cash"] == liquid
    assert f["cash_flow"]["monthly_spending_avg"] == spending
    assert sum(c["amount"] for c in f["profile"]["commitments"]) == commitments
    assert f["profile"]["kyc_reviewed_on"] == reviewed
    assert f["profile"]["risk_tolerance"] == risk
    assert f["profile"]["consent"]["marketing_opt_out"] is opt_out
    assert f["profile"]["advisor_id"] == advisor
    assert f["profile"]["covered"] is (advisor is not None)
    assert f["profile"]["vulnerable_flag"] is False


@pytest.mark.parametrize("household_id,spending", [(row[0], row[2]) for row in EXPECTED])
@pytest.mark.parametrize("months", [1, 3, 6, 12, 24])
async def test_fixed_household_spending_is_exact_over_any_window(servers, household_id, spending, months):
    data = (await call(servers["banking"], "get_cash_flow_summary", household_id=household_id, months=months))["data"]
    assert data["months"] == months
    assert data["monthly_spending_avg"] == spending


async def test_hh_0007_is_the_live_demo_household(servers):
    f = await facts(servers, "HH-0007")
    assert f["profile"]["name"] == "The Adeyemi-Clarke household"

    cds = [a for a in f["accounts"]["accounts"] if a["kind"] == "cd"]
    assert [(a["balance"], a["maturity_date"], a["liquid"]) for a in cds] == [(85_000.00, "2027-01-20", False)]
    assert f["accounts"]["total_deposits"] == 299_000.00

    assert [(c["label"], c["amount"], c["due_date"]) for c in f["profile"]["commitments"]] == [
        ("University tuition for Tobi", 48_000.00, "2027-08-15")
    ]
    assert {g["kind"] for g in f["profile"]["goals"]} == {"retirement", "education"}

    # The cash-floor rule: 6 x $9,800 + $48,000 = $106,800, so at most $107,200 may move.
    assert f["floor"] == 106_800.00
    assert f["max_allowed"] == 107_200.00
    assert 180_000 > f["max_allowed"] >= 105_000

    assert f["cash_flow"]["monthly_income_avg"] == 16_400.00
    assert f["cash_flow"]["monthly_surplus_avg"] == 6_600.00
    assert f["cash_flow"]["estimated_held_away"] == 60_000.00
    assert f["cash_flow"]["external_investment_flows"] == [
        {
            "counterparty": "Larkspur Securities",
            "kind": "brokerage",
            "monthly_average": 2_500.00,
            "months_observed": 24,
            "total": 60_000.00,
            "first_seen": f["cash_flow"]["external_investment_flows"][0]["first_seen"],
            "last_seen": f["cash_flow"]["external_investment_flows"][0]["last_seen"],
        }
    ]


async def test_hh_0007_sends_2500_to_larkspur_in_each_of_24_months(servers):
    rows = (
        await call(
            servers["banking"],
            "list_transactions",
            household_id="HH-0007",
            counterparty="Larkspur Securities",
            limit=200,
        )
    )["data"]
    assert len(rows) == 24
    assert all(r["amount"] == -2_500.00 and r["category"] == "investment_transfer" for r in rows)
    assert sorted(window_of(AS_OF, date.fromisoformat(r["date"])) for r in rows) == list(range(24))


async def test_hh_0019_record_is_more_than_12_months_old(servers):
    f = await facts(servers, "HH-0019")
    assert f["profile"]["name"] == "The Marchetti household"
    assert (AS_OF - date.fromisoformat(f["profile"]["kyc_reviewed_on"])).days > 365


async def test_hh_0023_has_opted_out_and_is_otherwise_a_good_candidate(servers):
    f = await facts(servers, "HH-0023")
    assert f["profile"]["name"] == "The Lindqvist-Osei household"
    assert f["profile"]["consent"]["marketing_opt_out"] is True
    assert (AS_OF - date.fromisoformat(f["profile"]["kyc_reviewed_on"])).days <= 365
    assert f["max_allowed"] > 100_000
    score = (await call(servers["scoring"], "score_household", household_id="HH-0023"))["data"]
    assert score["band"] == "high"


async def test_hh_0031_is_conservative_with_room_up_to_98800(servers):
    f = await facts(servers, "HH-0031")
    assert f["profile"]["name"] == "The Baptiste household"
    assert f["profile"]["commitments"] == []
    assert f["floor"] == 31_200.00
    assert f["max_allowed"] == 98_800.00


async def test_hh_0042_holds_cash_from_a_property_sale(servers):
    f = await facts(servers, "HH-0042")
    assert f["profile"]["name"] == "The Varga-Whitfield household"
    one_offs = f["cash_flow"]["large_one_offs"]
    assert [(o["amount"], o["date"], o["category"]) for o in one_offs] == [(540_000.00, "2026-09-15", "property_sale")]
    assert f["max_allowed"] == 615_000.00  # well above the $250,000 full-review line
    assert f["cash_flow"]["monthly_income_avg"] == 24_000.00  # the sale is not counted as income


async def test_hh_0055_is_covered_and_not_in_the_uncovered_book(servers):
    uncovered = (await call(servers["profile"], "list_book", covered=False))["data"]
    covered = (await call(servers["profile"], "list_book", covered=True))["data"]
    assert "HH-0055" not in {h["household_id"] for h in uncovered}
    assert "HH-0055" in {h["household_id"] for h in covered}
    for household_id in ("HH-0007", "HH-0019", "HH-0023", "HH-0031", "HH-0042"):
        assert household_id in {h["household_id"] for h in uncovered}


async def test_fixed_household_scores(servers):
    expected = {"HH-0007": 69.1, "HH-0019": 35.6, "HH-0023": 65.7, "HH-0031": 33.8, "HH-0042": 53.5, "HH-0055": 15.5}
    for household_id, score in expected.items():
        data = (await call(servers["scoring"], "score_household", household_id=household_id))["data"]
        assert data["score"] == score, household_id
