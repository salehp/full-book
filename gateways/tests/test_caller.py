"""The caller check: every server refuses a call the app did not sign, and logs who called."""

from __future__ import annotations

import logging
import time

import pytest
from conftest import CALLER_KEY, call, caller_meta
from fastmcp import Client
from fastmcp.exceptions import ToolError

from fullbook_gateways.caller import META_KEY, WRITERS, CallerRefused, sign_caller, verify_caller
from fullbook_gateways.domains import drafts
from fullbook_gateways.servers import WRITE_TOOLS

HH = {"household_id": "HH-0007"}


def token(**changes) -> str:
    claims = {"actor": "agent:planner", "run_id": "RUN-1", "tool": "banking.get_accounts", "household_id": "HH-0007"}
    return sign_caller(**{**claims, "key": CALLER_KEY, **changes})


async def refused(server, tool: str, arguments: dict, meta: dict | None, reason: str) -> None:
    async with Client(server) as client:
        with pytest.raises(ToolError, match=f"Caller refused.*{reason}"):
            await client.call_tool(tool, arguments, meta=meta)


def test_a_valid_token_names_the_caller():
    caller = verify_caller(token(user_id="advisor-1"), CALLER_KEY, tool="banking.get_accounts", arguments=HH)
    assert (caller.actor, caller.run_id, caller.household_id, caller.user_id) == (
        "agent:planner",
        "RUN-1",
        "HH-0007",
        "advisor-1",
    )


@pytest.mark.parametrize(
    "bad,reason",
    [
        (None, "no caller token"),
        ("", "no caller token"),
        ("not-a-token", "missing or malformed"),
        (token(key="another-key"), "signature does not match"),
        (token(now=time.time() - 3600), "expired"),
        (token(tool="banking.list_transactions"), "is for banking.list_transactions"),
        (token(household_id="HH-0031"), "different household"),
        (token(household_id=None), "different household"),
        (token(actor=""), "does not name an actor"),
    ],
)
def test_a_token_that_does_not_fit_the_call_is_refused(bad, reason):
    with pytest.raises(CallerRefused, match=reason):
        verify_caller(bad, CALLER_KEY, tool="banking.get_accounts", arguments=HH)


def test_a_token_cannot_be_changed_after_it_is_signed():
    body, signature = token().split(".")
    other_body = token(actor="system:release").split(".")[0]
    with pytest.raises(CallerRefused, match="signature does not match"):
        verify_caller(f"{other_body}.{signature}", CALLER_KEY, tool="banking.get_accounts", arguments=HH)
    assert verify_caller(f"{body}.{signature}", CALLER_KEY, tool="banking.get_accounts", arguments=HH)


def test_only_the_release_code_may_call_a_tool_that_writes():
    assert {"system:release"} == WRITERS
    writer = token(actor="system:release", tool="drafts.create_plan_draft", household_id=None)
    assert verify_caller(writer, CALLER_KEY, tool="drafts.create_plan_draft", writes=True).actor == "system:release"
    for actor in ("agent:planner", "agent:ask", "user:advisor-1", "system:policy"):
        with pytest.raises(CallerRefused, match="may not call a tool that writes"):
            verify_caller(
                token(actor=actor, tool="drafts.create_plan_draft", household_id=None),
                CALLER_KEY,
                tool="drafts.create_plan_draft",
                writes=True,
            )


async def test_every_server_refuses_a_call_with_no_token(servers):
    """Six servers, one tool each. A client in the same process is refused like any other."""
    probes = {
        "banking": ("get_accounts", HH),
        "profile": ("get_profile", HH),
        "planning": ("project_plan", {**HH, "invest_amount": 1000}),
        "products": ("list_portfolios", {}),
        "scoring": ("score_household", HH),
        "drafts": ("get_draft", {"draft_id": "DRF-NOPE"}),
    }
    assert set(probes) == set(servers)
    for domain, (tool, arguments) in probes.items():
        await refused(servers[domain], tool, arguments, None, "no caller token")
        await refused(servers[domain], tool, arguments, {META_KEY: "forged.token"}, "")


async def test_the_server_checks_the_tool_and_the_household_in_the_token(servers):
    banking = servers["banking"]
    # A token for one tool does not open another, and a token for one household does not open another.
    for_accounts = caller_meta("banking", "get_accounts", HH)
    await refused(banking, "list_transactions", HH, for_accounts, "not for banking.list_transactions")
    await refused(banking, "get_accounts", {"household_id": "HH-0031"}, for_accounts, "different household")
    assert (await call(banking, "get_accounts", **HH))["data"]["household_id"] == "HH-0007"


async def test_the_drafts_server_refuses_a_write_by_an_agent(fresh_servers):
    server = fresh_servers["drafts"]
    arguments = {
        "plan_id": "PLAN-0007-1",
        "version": 1,
        "title": "Plan",
        "body_markdown": "# Plan",
        "idempotency_key": "caller-test",
    }
    by_planner = caller_meta("drafts", "create_plan_draft", arguments, actor="agent:planner")
    await refused(server, "create_plan_draft", arguments, by_planner, "agent:planner may not call a tool that writes")
    draft = await call(server, "create_plan_draft", **arguments)  # as system:release
    assert draft["data"]["status"] == "draft"
    # Anyone the app signs for may read a draft.
    read = {"draft_id": draft["data"]["draft_id"]}
    async with Client(server) as client:
        result = await client.call_tool(
            "get_draft", read, meta=caller_meta("drafts", "get_draft", read, actor="user:advisor-1")
        )
    assert result.structured_content["data"]["draft_id"] == draft["data"]["draft_id"]


async def test_the_list_of_tools_that_write_matches_the_tools_own_hints(servers):
    assert WRITE_TOOLS == {"drafts": drafts.WRITE_TOOLS}
    for domain, server in servers.items():
        async with Client(server) as client:
            writers = {t.name for t in await client.list_tools() if not t.annotations.read_only_hint}
        assert writers == set(WRITE_TOOLS.get(domain, ())), domain


async def test_the_caller_is_logged_and_so_is_a_refusal(servers, caplog):
    caplog.set_level(logging.INFO, logger="fullbook_gateways.calls")
    logging.getLogger("fullbook_gateways.calls").propagate = True
    await call(servers["banking"], "get_accounts", **HH)
    await refused(servers["banking"], "get_accounts", HH, None, "no caller token")
    lines = [record.getMessage() for record in caplog.records if record.name == "fullbook_gateways.calls"]
    assert "call tool=banking.get_accounts actor=agent:planner user=- run=RUN-TEST household=HH-0007" in lines
    assert any(line.startswith("refused tool=banking.get_accounts reason=") for line in lines)


async def test_every_tool_publishes_the_shape_of_its_result(servers):
    """A typed return gives an output schema, so a client sees {data, evidence} before it calls."""
    for domain, server in servers.items():
        async with Client(server) as client:
            for tool in await client.list_tools():
                schema = tool.output_schema
                assert schema and schema["type"] == "object", f"{domain}.{tool.name}"
                assert set(schema["required"]) == {"data", "evidence"}, f"{domain}.{tool.name}"
                assert schema["properties"]["evidence"]["type"] == "array"
