"""Evidence refs match the contract, and labels and values read like a person wrote them."""

from __future__ import annotations

from conftest import call


def refs(payload: dict) -> list[str]:
    return [e["ref"] for e in payload["evidence"]]


async def test_every_evidence_item_names_its_source_and_reads_plainly(servers):
    payloads = {
        "banking": await call(servers["banking"], "get_cash_flow_summary", household_id="HH-0042"),
        "profile": await call(servers["profile"], "get_profile", household_id="HH-0007"),
        "planning": await call(servers["planning"], "project_plan", household_id="HH-0007", invest_amount=105_000),
        "products": await call(servers["products"], "list_portfolios"),
        "scoring": await call(servers["scoring"], "score_household", household_id="HH-0007"),
    }
    for domain, payload in payloads.items():
        assert payload["evidence"], domain
        for item in payload["evidence"]:
            assert set(item) == {"ref", "label", "value", "source", "as_of"}
            assert item["source"] == domain
            assert item["ref"].startswith(f"{domain}:")
            assert item["label"] and item["value"] and item["as_of"]
            assert len(set(refs(payload))) == len(refs(payload))


async def test_get_accounts_evidence(servers):
    payload = await call(servers["banking"], "get_accounts", household_id="HH-0007")
    account_ids = [a["account_id"] for a in payload["data"]["accounts"]]
    assert refs(payload) == [f"banking:account:{a}" for a in account_ids] + [
        "banking:totals:HH-0007:liquid_cash",
        "banking:totals:HH-0007:deposits",
        "banking:totals:HH-0007:investments_at_bank",
        "banking:totals:HH-0007:liabilities",
    ]
    by_ref = {e["ref"]: e for e in payload["evidence"]}
    liquid = by_ref["banking:totals:HH-0007:liquid_cash"]
    assert (liquid["label"], liquid["value"]) == ("Liquid cash (checking and savings)", "$214,000")
    cd = next(e for e in payload["evidence"] if "Certificate of Deposit" in e["label"])
    assert cd["value"] == "$85,000 at 4.10%, matures January 20, 2027"


async def test_cash_flow_evidence(servers):
    payload = await call(servers["banking"], "get_cash_flow_summary", household_id="HH-0007")
    assert refs(payload) == [
        "banking:cashflow:HH-0007:income",
        "banking:cashflow:HH-0007:spending",
        "banking:cashflow:HH-0007:surplus",
        "banking:cashflow:HH-0007:held_away",
        "banking:external_flow:HH-0007:larkspur-securities",
    ]
    by_ref = {e["ref"]: e for e in payload["evidence"]}
    assert by_ref["banking:cashflow:HH-0007:spending"]["value"] == "$9,800 a month"
    assert by_ref["banking:external_flow:HH-0007:larkspur-securities"]["value"] == (
        "$2,500 a month in each of the last 24 months, $60,000 in total"
    )
    assert "not a balance" in by_ref["banking:cashflow:HH-0007:held_away"]["label"]


async def test_cash_flow_evidence_cites_large_one_offs_as_transactions(servers):
    payload = await call(servers["banking"], "get_cash_flow_summary", household_id="HH-0042")
    one_off = payload["data"]["large_one_offs"][0]
    assert refs(payload)[-1] == f"banking:transaction:{one_off['transaction_id']}"
    assert payload["evidence"][-1]["value"] == "$540,000 in from Property sale proceeds"


async def test_list_transactions_evidence(servers):
    payload = await call(servers["banking"], "list_transactions", household_id="HH-0007", limit=7)
    assert refs(payload) == [f"banking:transaction:{t['transaction_id']}" for t in payload["data"]]


async def test_profile_evidence(servers):
    payload = await call(servers["profile"], "get_profile", household_id="HH-0007")
    profile = payload["data"]
    assert sorted(refs(payload)) == sorted(
        ["profile:household:HH-0007", "profile:kyc:HH-0007", "profile:risk:HH-0007", "profile:consent:HH-0007"]
        + [f"profile:goal:{g['goal_id']}" for g in profile["goals"]]
        + [f"profile:commitment:{c['commitment_id']}" for c in profile["commitments"]]
        + [f"profile:life_event:{e['event_id']}" for e in profile["life_events"]]
    )
    assert [g["goal_id"] for g in profile["goals"]] == ["GOAL-0007-1", "GOAL-0007-2"]
    by_ref = {e["ref"]: e for e in payload["evidence"]}
    assert by_ref["profile:kyc:HH-0007"]["value"] == "July 8, 2026 (160 days before December 15, 2026)"
    assert by_ref["profile:risk:HH-0007"]["value"] == "Balanced"
    commitment = by_ref[f"profile:commitment:{profile['commitments'][0]['commitment_id']}"]
    assert commitment["value"] == "$48,000 due August 15, 2027"
    opted_out = await call(servers["profile"], "get_profile", household_id="HH-0023")
    consent = next(e for e in opted_out["evidence"] if e["ref"] == "profile:consent:HH-0023")
    assert consent["value"].startswith("Opted out of marketing contact.")


async def test_planning_evidence(servers):
    payload = await call(
        servers["planning"], "project_plan", household_id="HH-0007", invest_amount=105_000, portfolio_id="MP-BAL"
    )
    projection_id = payload["data"]["projection_id"]
    assert projection_id.startswith("PRJ-")
    assert refs(payload) == [f"planning:projection:{projection_id}"] + [
        f"planning:goal:{projection_id}:{g['goal_id']}" for g in payload["data"]["goal_results"]
    ]
    assert payload["evidence"][0]["label"] == "Projection over 20 years: invest $105,000 in Balanced Growth"
    assert "with the proposal" in payload["evidence"][1]["value"]


async def test_products_scoring_and_drafts_evidence(servers, fresh_servers):
    shelf = await call(servers["products"], "list_portfolios")
    assert refs(shelf) == [f"products:portfolio:{p['portfolio_id']}" for p in shelf["data"]]
    assert refs(await call(servers["products"], "get_portfolio", portfolio_id="MP-BAL")) == [
        "products:portfolio:MP-BAL"
    ]
    assert "Not on the approved shelf" in shelf["evidence"][3]["value"]

    score = await call(servers["scoring"], "score_household", household_id="HH-0007")
    assert refs(score) == ["scoring:score:HH-0007"]
    assert score["evidence"][0]["value"].startswith("69.1 of 100, high.")

    draft = await call(
        fresh_servers["drafts"],
        "create_meeting_invite_draft",
        plan_id="PLAN-0007-1",
        version=1,
        household_id="HH-0007",
        body_markdown="Shall we meet?",
        idempotency_key="evidence-test",
    )
    assert refs(draft) == [f"drafts:draft:{draft['data']['draft_id']}"]
    assert draft["evidence"][0]["value"].startswith("Draft, not released.")
    fetched = await call(fresh_servers["drafts"], "get_draft", draft_id=draft["data"]["draft_id"])
    assert refs(fetched) == refs(draft)
