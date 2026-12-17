"""Every tool, over an in-memory client: names, arguments, shapes and errors."""

from __future__ import annotations

import pytest
from conftest import call, call_raw
from fastmcp import Client
from fastmcp.exceptions import ToolError

# docs/architecture/contracts.md, section 2: tool names and argument names, per server.
CONTRACT_TOOLS = {
    "banking": {
        "get_accounts": ["household_id"],
        "get_cash_flow_summary": ["household_id", "months"],
        "list_transactions": ["household_id", "counterparty", "category", "limit"],
    },
    "profile": {"list_book": ["covered"], "get_profile": ["household_id"]},
    "planning": {"project_plan": ["household_id", "invest_amount", "portfolio_id", "monthly_contribution", "years"]},
    "products": {"list_portfolios": [], "get_portfolio": ["portfolio_id"]},
    "scoring": {"score_household": ["household_id"]},
    "drafts": {
        "create_plan_draft": ["plan_id", "version", "title", "body_markdown", "idempotency_key"],
        "create_meeting_invite_draft": ["plan_id", "version", "household_id", "body_markdown", "idempotency_key"],
        "release_draft": ["draft_id", "approval_token"],
        "get_draft": ["draft_id"],
    },
}
CONTRACT_DEFAULTS = {
    ("banking", "get_cash_flow_summary", "months"): 24,
    ("banking", "list_transactions", "counterparty"): None,
    ("banking", "list_transactions", "category"): None,
    ("banking", "list_transactions", "limit"): 20,
    ("profile", "list_book", "covered"): None,
    ("planning", "project_plan", "portfolio_id"): None,
    ("planning", "project_plan", "monthly_contribution"): 0,
    ("planning", "project_plan", "years"): 20,
    # Optional in the schema, so a release with no token is refused by the server in its own words.
    ("drafts", "release_draft", "approval_token"): None,
}


async def test_servers_are_keyed_by_domain(servers):
    assert set(servers) == set(CONTRACT_TOOLS)


@pytest.mark.parametrize("domain", sorted(CONTRACT_TOOLS))
async def test_tool_names_arguments_and_defaults_match_the_contract(servers, domain):
    async with Client(servers[domain]) as client:
        tools = {t.name: t for t in await client.list_tools()}
    assert set(tools) == set(CONTRACT_TOOLS[domain])
    for name, arguments in CONTRACT_TOOLS[domain].items():
        schema = tools[name].input_schema
        assert list(schema["properties"]) == arguments, name
        for argument in arguments:
            default = CONTRACT_DEFAULTS.get((domain, name, argument), "required")
            if default == "required":
                assert argument in schema["required"], (name, argument)
            else:
                assert schema["properties"][argument]["default"] == default, (name, argument)
            assert schema["properties"][argument].get("description"), (name, argument)
        description = tools[name].description
        assert description and "\n" not in description and len(description) < 200, name


async def test_no_tool_can_trade_move_money_send_or_change_a_customer_record(servers):
    """Principle 4: no tool, no action."""
    banned = ("trade", "order", "buy", "sell", "transfer", "pay", "send", "email", "notify", "deny", "update", "delete")
    writers = []
    for domain, server in servers.items():
        async with Client(server) as client:
            for tool in await client.list_tools():
                assert not any(word in tool.name for word in banned), tool.name
                if not tool.annotations.read_only_hint:
                    writers.append(f"{domain}.{tool.name}")
    assert sorted(writers) == [
        "drafts.create_meeting_invite_draft",
        "drafts.create_plan_draft",
        "drafts.release_draft",
    ]


async def test_banking_tools_return_the_contract_shapes(servers, contract):
    accounts = await call(servers["banking"], "get_accounts", household_id="HH-0007")
    parsed = contract.AccountsData.model_validate(accounts["data"])
    assert parsed.household_id == "HH-0007"
    assert parsed.total_deposits == parsed.total_liquid_cash + sum(a.balance for a in parsed.accounts if a.kind == "cd")
    assert all(a.liquid == (a.kind in ("checking", "savings")) for a in parsed.accounts)

    summary = await call(servers["banking"], "get_cash_flow_summary", household_id="HH-0042", months=12)
    flow = contract.CashFlowSummary.model_validate(summary["data"])
    assert flow.months == 12
    assert flow.monthly_surplus_avg == pytest.approx(flow.monthly_income_avg - flow.monthly_spending_avg)
    assert flow.estimated_held_away == sum(f.total for f in flow.external_investment_flows)

    listing = await call(servers["banking"], "list_transactions", household_id="HH-0007")
    rows = [contract.Transaction.model_validate(r) for r in listing["data"]]
    assert len(rows) == 20
    assert [r.date for r in rows] == sorted((r.date for r in rows), reverse=True)  # newest first
    for payload in (accounts, summary, listing):
        assert [contract.Evidence.model_validate(e) for e in payload["evidence"]]


async def test_list_transactions_filters(servers):
    salary = (await call(servers["banking"], "list_transactions", household_id="HH-0007", category="salary", limit=5))[
        "data"
    ]
    assert len(salary) == 5 and all(r["category"] == "salary" and r["amount"] > 0 for r in salary)
    partial = (await call(servers["banking"], "list_transactions", household_id="HH-0007", counterparty="larkspur"))[
        "data"
    ]
    assert len(partial) == 20 and all(r["counterparty"] == "Larkspur Securities" for r in partial)
    none = (await call(servers["banking"], "list_transactions", household_id="HH-0031", counterparty="Larkspur"))[
        "data"
    ]
    assert none == []


async def test_profile_tools_return_the_contract_shapes(servers, contract):
    book = await call(servers["profile"], "list_book")
    assert len(book["data"]) == 60 and book["evidence"] == []
    summaries = [contract.HouseholdSummary.model_validate(h) for h in book["data"]]
    assert set(book["data"][0]) == set(contract.HouseholdSummary.model_fields)
    assert sum(1 for h in summaries if not h.covered) == 40
    assert len((await call(servers["profile"], "list_book", covered=False))["data"]) == 40
    assert len((await call(servers["profile"], "list_book", covered=True))["data"]) == 20

    profile = await call(servers["profile"], "get_profile", household_id="HH-0007")
    parsed = contract.Profile.model_validate(profile["data"])
    assert set(profile["data"]) == set(contract.Profile.model_fields)
    assert [m.role for m in parsed.members][:2] == ["primary", "partner"]
    assert [g.priority for g in parsed.goals] == [1, 2]


async def test_products_tools_return_the_contract_shapes(servers, contract):
    shelf = await call(servers["products"], "list_portfolios")
    portfolios = [contract.Portfolio.model_validate(p) for p in shelf["data"]]
    assert [p.portfolio_id for p in portfolios] == ["MP-CON", "MP-BAL", "MP-GRO", "MP-THM"]
    assert [p.on_shelf for p in portfolios] == [True, True, True, False]
    one = await call(servers["products"], "get_portfolio", portfolio_id="MP-THM")
    assert one["data"] == shelf["data"][3]
    assert contract.Portfolio.model_validate(one["data"]).risk_band == "growth"


async def test_planning_scoring_and_drafts_return_the_contract_shapes(servers, fresh_servers, contract):
    projection = await call(
        servers["planning"], "project_plan", household_id="HH-0007", invest_amount=105_000, portfolio_id="MP-BAL"
    )
    assert contract.Projection.model_validate(projection["data"]).household_id == "HH-0007"
    score = await call(servers["scoring"], "score_household", household_id="HH-0007")
    assert contract.Score.model_validate(score["data"]).model_version == "scorecard-v1"
    draft = await call(
        fresh_servers["drafts"],
        "create_plan_draft",
        plan_id="PLAN-0007-1",
        version=1,
        title="Plan for The Adeyemi-Clarke household",
        body_markdown="# Plan",
        idempotency_key="shape-test",
    )
    assert contract.Draft.model_validate(draft["data"]).status == "draft"
    assert set(draft["data"]) == set(contract.Draft.model_fields)


@pytest.mark.parametrize(
    "domain,tool,arguments",
    [
        ("banking", "get_accounts", {"household_id": "HH-9999"}),
        ("banking", "get_cash_flow_summary", {"household_id": "HH-9999"}),
        ("banking", "list_transactions", {"household_id": "HH-9999"}),
        ("profile", "get_profile", {"household_id": "HH-9999"}),
        ("planning", "project_plan", {"household_id": "HH-9999", "invest_amount": 1000}),
        ("products", "get_portfolio", {"portfolio_id": "MP-NOPE"}),
        ("scoring", "score_household", {"household_id": "HH-9999"}),
        ("drafts", "get_draft", {"draft_id": "DRF-NOPE"}),
        ("drafts", "release_draft", {"draft_id": "DRF-NOPE", "approval_token": "x.y"}),
    ],
)
async def test_unknown_ids_are_tool_errors(servers, domain, tool, arguments):
    with pytest.raises(ToolError, match=r"No (household|portfolio|draft) with id"):
        await call_raw(servers[domain], tool, arguments)
