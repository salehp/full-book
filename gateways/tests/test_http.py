"""A real HTTP round trip: uvicorn serves the ASGI app and an MCP client calls it by URL."""

from __future__ import annotations

import socket
import threading
import time

import httpx
import pytest
import uvicorn
from conftest import ADMIN_SECRET, AS_OF, SEED, SIGNING_KEY, caller_meta
from fastmcp import Client

from fullbook_gateways.app import create_app
from fullbook_gateways.tokens import sign_approval


@pytest.fixture(scope="module")
def base_url(tmp_path_factory):
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        port = probe.getsockname()[1]
    app = create_app(tmp_path_factory.mktemp("http-data"), SEED, AS_OF)
    server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="warning"))
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()
    deadline = time.time() + 10
    while not server.started:
        assert time.time() < deadline, "the gateways app did not start"
        time.sleep(0.02)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    thread.join(timeout=10)


async def over_http(base_url: str, domain: str, tool: str, **arguments) -> dict:
    async with Client(f"{base_url}/{domain}/mcp") as client:
        result = await client.call_tool(tool, arguments, meta=caller_meta(domain, tool, arguments))
    return result.structured_content


def test_health(base_url):
    response = httpx.get(f"{base_url}/health")
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "ok"
    assert body["as_of_date"] == "2026-12-15" and body["seed"] == SEED
    assert set(body["servers"]) == {"banking", "profile", "planning", "products", "scoring", "drafts"}


async def test_each_server_lists_its_tools_over_http(base_url):
    counts = {}
    for domain in ("banking", "profile", "planning", "products", "scoring", "drafts"):
        async with Client(f"{base_url}/{domain}/mcp") as client:
            counts[domain] = len(await client.list_tools())
    assert counts == {"banking": 3, "profile": 2, "planning": 1, "products": 2, "scoring": 1, "drafts": 4}


async def test_one_tool_per_server_over_http(base_url):
    accounts = await over_http(base_url, "banking", "get_accounts", household_id="HH-0007")
    assert accounts["data"]["total_liquid_cash"] == 214_000.00
    assert accounts["evidence"][-4]["ref"] == "banking:totals:HH-0007:liquid_cash"

    profile = await over_http(base_url, "profile", "get_profile", household_id="HH-0023")
    assert profile["data"]["consent"]["marketing_opt_out"] is True

    projection = await over_http(base_url, "planning", "project_plan", household_id="HH-0007", invest_amount=105_000)
    assert projection["data"]["projection_id"].startswith("PRJ-")

    shelf = await over_http(base_url, "products", "list_portfolios")
    assert [p["portfolio_id"] for p in shelf["data"]] == ["MP-CON", "MP-BAL", "MP-GRO", "MP-THM"]

    score = await over_http(base_url, "scoring", "score_household", household_id="HH-0007")
    assert score["data"]["score"] == 69.1


async def test_draft_release_and_reset_over_http(base_url):
    draft = await over_http(
        base_url,
        "drafts",
        "create_plan_draft",
        plan_id="PLAN-0007-1",
        version=1,
        title="Plan",
        body_markdown="# Plan",
        idempotency_key="http-test",
    )
    draft_id = draft["data"]["draft_id"]

    async with Client(f"{base_url}/drafts/mcp") as client:
        arguments = {"draft_id": draft_id, "approval_token": "forged.token"}
        refused = await client.call_tool(
            "release_draft", arguments, raise_on_error=False, meta=caller_meta("drafts", "release_draft", arguments)
        )
    assert refused.is_error and "Release refused" in refused.content[0].text

    token = sign_approval(
        {
            "plan_id": "PLAN-0007-1",
            "version": 1,
            "draft_ids": [draft_id],
            "approver": "advisor-1",
            "exp": int(time.time()) + 600,
        },
        SIGNING_KEY,
    )
    released = await over_http(base_url, "drafts", "release_draft", draft_id=draft_id, approval_token=token)
    assert released["data"]["status"] == "released"

    assert httpx.get(f"{base_url}/admin/reset").status_code == 405  # reset is POST only
    # The reset deletes every draft, so it needs the admin secret.
    for headers in ({}, {"X-Admin-Secret": "wrong"}):
        assert httpx.post(f"{base_url}/admin/reset", headers=headers).status_code == 401
    still_there = await over_http(base_url, "drafts", "get_draft", draft_id=draft_id)
    assert still_there["data"]["status"] == "released"
    reset = httpx.post(f"{base_url}/admin/reset", headers={"X-Admin-Secret": ADMIN_SECRET})
    assert reset.status_code == 200 and reset.json()["ok"] is True

    async with Client(f"{base_url}/drafts/mcp") as client:
        arguments = {"draft_id": draft_id}
        gone = await client.call_tool(
            "get_draft", arguments, raise_on_error=False, meta=caller_meta("drafts", "get_draft", arguments)
        )
    assert gone.is_error and "No draft with id" in gone.content[0].text
    accounts = await over_http(base_url, "banking", "get_accounts", household_id="HH-0031")
    assert accounts["data"]["total_liquid_cash"] == 130_000.00


async def test_a_call_with_no_caller_token_is_refused_over_http(base_url):
    """The port is not enough. A call the app did not sign is refused by the server itself."""
    async with Client(f"{base_url}/banking/mcp") as client:
        refused = await client.call_tool("get_accounts", {"household_id": "HH-0007"}, raise_on_error=False)
    assert refused.is_error and "Caller refused" in refused.content[0].text
