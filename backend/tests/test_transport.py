"""The transport: long-lived clients, the caller token, timeouts, retries and honest errors.

The HTTP tests run a real MCP server on a local port.
"""

from __future__ import annotations

import asyncio
import logging
import socket
import time
from contextlib import asynccontextmanager

import pytest
import uvicorn
from fastmcp import FastMCP
from starlette.applications import Starlette
from starlette.routing import Mount

from fullbook.domain.errors import ToolCallError
from fullbook.tools import transport
from fullbook.tools.executor import ToolDenied, ToolExecutor
from fullbook.tools.transport import CALLER_META_KEY, Caller, HttpConnector, InMemoryConnector, sign_caller_token
from fullbook_gateways.caller import CallerRefused, verify_caller

from .conftest import CALLER_KEY

EVIDENCE = {
    "ref": "banking:totals:HH-0007:liquid_cash",
    "label": "Liquid cash",
    "value": "$214,000",
    "source": "banking",
    "as_of": "2026-12-15",
}
PLANNER = Caller(actor="agent:planner", run_id="RUN-1", household_id="HH-0007", user_id="advisor-1")
HH = {"household_id": "HH-0007"}


def banking_server(seen: list | None = None) -> FastMCP:
    """A tiny stand-in shaped like a gateway: tool names without a prefix, {data, evidence} results.

    It has no caller check of its own. It records the `_meta` block of each call in `seen`.
    """
    from fastmcp.server.dependencies import get_context

    mcp = FastMCP("banking")

    @mcp.tool
    def get_accounts(household_id: str) -> dict:
        """Read accounts."""
        if seen is not None:
            seen.append(dict(get_context().request_context.meta or {}))
        if household_id != "HH-0007":
            raise ValueError(f"unknown household {household_id}")
        return {"data": {"household_id": household_id, "total_liquid_cash": 214000.0}, "evidence": [EVIDENCE]}

    @mcp.tool
    async def slow(seconds: float) -> dict:
        """Answer after a while."""
        if seen is not None:
            seen.append("slow")
        await asyncio.sleep(seconds)
        return {"data": {}, "evidence": []}

    @mcp.tool
    def not_an_envelope() -> dict:
        """Answer in the wrong shape."""
        return {"rows": []}

    return mcp


@pytest.fixture(autouse=True)
def _quiet_server_logs():
    logging.getLogger("fastmcp").setLevel(logging.CRITICAL)
    logging.getLogger("mcp").setLevel(logging.CRITICAL)


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


@asynccontextmanager
async def serving(server: FastMCP, port: int | None = None):
    """Serve `server` at http://127.0.0.1:<port>/banking/mcp for the length of the block."""
    port = port or free_port()
    mcp_app = server.http_app(path="/mcp", stateless_http=True, json_response=True)
    app = Starlette(routes=[Mount("/banking", app=mcp_app)], lifespan=mcp_app.lifespan)
    uvicorn_server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=port, log_level="error"))
    task = asyncio.create_task(uvicorn_server.serve())
    try:
        for _ in range(200):
            if uvicorn_server.started:
                break
            await asyncio.sleep(0.02)
        assert uvicorn_server.started, "the test MCP server did not start"
        yield f"http://127.0.0.1:{port}"
    finally:
        uvicorn_server.should_exit = True
        await task


def how(timeout: float = 5, retry: bool = False, caller: Caller = PLANNER) -> dict:
    return {"caller": caller, "timeout": timeout, "retry": retry}


# ---- the in-memory connector ---------------------------------------------------------------------


async def test_in_memory_connector_calls_a_fastmcp_server():
    connector = InMemoryConnector({"banking": banking_server()})
    envelope = await connector.call("banking", "get_accounts", HH, **how())
    assert envelope.data == {"household_id": "HH-0007", "total_liquid_cash": 214000.0}
    assert envelope.evidence[0].ref == "banking:totals:HH-0007:liquid_cash"
    assert envelope.evidence[0].as_of.isoformat() == "2026-12-15"


async def test_every_failure_says_what_kind_of_failure_it_was():
    connector = InMemoryConnector({"banking": banking_server()})
    cases = [
        ("banking", "get_accounts", {"household_id": "HH-9999"}, "tool", "unknown household HH-9999"),
        ("banking", "no_such_tool", {}, "tool", "no_such_tool"),
        ("profile", "get_profile", HH, "unreachable", "no profile gateway"),
        ("banking", "not_an_envelope", {}, "bad_result", "did not return"),
        ("banking", "slow", {"seconds": 1.5}, "timeout", "did not answer within 0.2 seconds"),
    ]
    for domain, tool, arguments, cause, text in cases:
        with pytest.raises(ToolCallError) as failed:
            await connector.call(domain, tool, arguments, **how(timeout=0.2))
        assert failed.value.cause == cause and text in failed.value.message, (tool, failed.value.message)


async def test_a_fault_on_this_side_is_not_reported_as_an_unreachable_gateway():
    """A call that fails before it is sent has the cause 'client'. It is not called an unreachable gateway."""
    connector = InMemoryConnector({"banking": banking_server()})
    with pytest.raises(ToolCallError) as failed:
        await connector.call("banking", "get_accounts", {"household_id": object()}, **how())  # cannot be sent as JSON
    assert failed.value.cause == "client"
    assert "before it reached the banking gateway" in failed.value.message
    assert "could not reach" not in failed.value.message


async def test_every_call_carries_a_caller_token_the_gateway_can_verify():
    seen: list = []
    connector = InMemoryConnector({"banking": banking_server(seen)})
    await connector.call("banking", "get_accounts", HH, **how())
    token = seen[0][CALLER_META_KEY]
    # The gateways project's own verifier accepts it, and reads back who called.
    caller = verify_caller(token, CALLER_KEY, tool="banking.get_accounts", arguments=HH)
    assert (caller.actor, caller.run_id, caller.household_id, caller.user_id) == (
        "agent:planner",
        "RUN-1",
        "HH-0007",
        "advisor-1",
    )
    # It is for this tool and this household only, and it is short-lived.
    with pytest.raises(CallerRefused):
        verify_caller(token, CALLER_KEY, tool="banking.list_transactions", arguments=HH)
    with pytest.raises(CallerRefused):
        verify_caller(token, CALLER_KEY, tool="banking.get_accounts", arguments={"household_id": "HH-0031"})
    with pytest.raises(CallerRefused, match="expired"):
        verify_caller(token, CALLER_KEY, tool="banking.get_accounts", arguments=HH, now=time.time() + 120)
    with pytest.raises(CallerRefused, match="signature"):
        verify_caller(token, "another-key", tool="banking.get_accounts", arguments=HH)


def test_the_app_and_the_gateways_sign_a_caller_token_the_same_way():
    from fullbook_gateways.caller import META_KEY, sign_caller

    assert CALLER_META_KEY == META_KEY
    ours = sign_caller_token(PLANNER, "banking.get_accounts", CALLER_KEY, 60, now=1_800_000_000)
    theirs = sign_caller(
        actor="agent:planner", run_id="RUN-1", tool="banking.get_accounts", household_id="HH-0007",
        user_id="advisor-1", key=CALLER_KEY, lifetime_seconds=60, now=1_800_000_000,
    )  # fmt: skip
    assert ours == theirs


async def test_the_real_gateways_refuse_the_app_when_the_caller_key_is_wrong(world, tmp_path):
    """The gateway checks the token on its own side. The executor reports the refusal as what it is."""
    from .test_agents_support import gateway_servers

    wrong_key = InMemoryConnector(gateway_servers(tmp_path / "other"), caller_key="not-the-shared-key")
    executor = ToolExecutor(wrong_key, world.audit, world.stores.evidence)
    run = world.run()
    with pytest.raises(ToolCallError) as failed:
        await executor.as_actor("agent:planner").call("banking.get_accounts", HH, run)
    assert failed.value.cause == "refused" and "Caller refused" in failed.value.message
    result = (await world.stores.audit.for_run(run.run_id))[-1]
    assert result.payload["ok"] is False and result.payload["cause"] == "refused"


async def test_the_drafts_gateway_refuses_a_write_from_an_agent_even_if_the_apps_scope_check_were_gone(world, tmp_path):
    """Scope is checked twice: by the executor, and by the server that owns the tool."""
    from .test_agents_support import gateway_servers

    connector = InMemoryConnector(gateway_servers(tmp_path / "other"))
    arguments = {"plan_id": "PLAN-0007-1", "version": 1, "title": "t", "body_markdown": "b", "idempotency_key": "k"}
    by_planner = Caller(actor="agent:planner", run_id="RUN-1")
    with pytest.raises(ToolCallError) as failed:
        await connector.call("drafts", "create_plan_draft", arguments, **how(caller=by_planner))
    assert failed.value.cause == "refused" and "may not call a tool that writes" in failed.value.message
    # The app's own check refuses the same call first, with a rule id.
    with pytest.raises(ToolDenied):
        await world.tools.as_actor("agent:planner").call("drafts.create_plan_draft", arguments, world.run())


# ---- retries -------------------------------------------------------------------------------------


class FlakyConnector(InMemoryConnector):
    """Fails the first attempts with a chosen cause, then behaves. Counts every attempt."""

    def __init__(self, servers, failures: int, cause: str) -> None:
        super().__init__(servers)
        self.failures, self.cause, self.attempts = failures, cause, 0

    async def _call_once(self, domain, tool, arguments, caller, timeout):
        self.attempts += 1
        if self.attempts <= self.failures:
            raise ToolCallError(domain, tool, "simulated", cause=self.cause)  # type: ignore[arg-type]
        return await super()._call_once(domain, tool, arguments, caller, timeout)


async def test_only_a_call_marked_safe_is_tried_again_and_only_once(monkeypatch):
    monkeypatch.setattr(transport, "RETRY_WAIT_SECONDS", 0)
    servers = {"banking": banking_server()}

    safe = FlakyConnector(servers, failures=1, cause="unreachable")
    assert (await safe.call("banking", "get_accounts", HH, **how(retry=True))).data and safe.attempts == 2

    not_safe = FlakyConnector(servers, failures=1, cause="unreachable")
    with pytest.raises(ToolCallError):
        await not_safe.call("banking", "get_accounts", HH, **how(retry=False))
    assert not_safe.attempts == 1  # a tool not marked safe is never sent twice

    twice = FlakyConnector(servers, failures=2, cause="timeout")
    with pytest.raises(ToolCallError) as failed:
        await twice.call("banking", "get_accounts", HH, **how(retry=True))
    assert twice.attempts == 2 and failed.value.cause == "timeout"  # one second try, no more

    # The tool's own error is an answer, not a fault of the connection. It is not tried again.
    for cause in ("tool", "refused", "bad_result", "client"):
        answered = FlakyConnector(servers, failures=1, cause=cause)
        with pytest.raises(ToolCallError):
            await answered.call("banking", "get_accounts", HH, **how(retry=True))
        assert answered.attempts == 1, cause


# ---- the HTTP connector --------------------------------------------------------------------------


async def test_http_connector_keeps_one_client_for_each_gateway():
    seen: list = []
    async with serving(banking_server(seen)) as base_url:
        connector = HttpConnector(base_url + "/")
        try:
            for _ in range(3):
                envelope = await connector.call("banking", "get_accounts", HH, **how())
                assert envelope.data["total_liquid_cash"] == 214000.0
            # Calls made at the same time share the one connection too.
            await asyncio.gather(*(connector.call("banking", "get_accounts", HH, **how()) for _ in range(4)))
            assert connector.connections_opened == 1
            assert len(seen) == 7 and all(CALLER_META_KEY in meta for meta in seen)

            # The tool's own error keeps the connection. It is the tool that failed, not the wire.
            with pytest.raises(ToolCallError, match="unknown household") as failed:
                await connector.call("banking", "get_accounts", {"household_id": "HH-9999"}, **how())
            assert failed.value.cause == "tool" and connector.connections_opened == 1
        finally:
            await connector.aclose()


async def test_http_connector_times_out_and_says_so():
    async with serving(banking_server()) as base_url:
        connector = HttpConnector(base_url)
        try:
            started = time.perf_counter()
            with pytest.raises(ToolCallError) as failed:
                await connector.call("banking", "slow", {"seconds": 1.5}, **how(timeout=0.3))
            assert failed.value.cause == "timeout" and "0.3 seconds" in failed.value.message
            assert time.perf_counter() - started < 3
            # After a timeout the connection is dropped, and the next call opens a new one.
            assert (await connector.call("banking", "get_accounts", HH, **how())).data
            assert connector.connections_opened == 2
        finally:
            await connector.aclose()


async def test_http_connector_reports_a_gateway_that_is_down_and_reconnects_when_it_is_back(monkeypatch):
    monkeypatch.setattr(transport, "RETRY_WAIT_SECONDS", 0)
    port = free_port()
    connector = HttpConnector(f"http://127.0.0.1:{port}")
    try:
        with pytest.raises(ToolCallError, match="could not reach the banking gateway") as failed:
            await connector.call("banking", "get_accounts", HH, **how(retry=True))
        assert failed.value.cause == "unreachable"
        async with serving(banking_server(), port):
            assert (await connector.call("banking", "get_accounts", HH, **how())).data
    finally:
        await connector.aclose()


async def test_a_gateway_can_be_given_its_own_address():
    """How an MCP server in front of another system is attached: a name and a URL."""
    async with serving(banking_server()) as base_url:
        connector = HttpConnector("http://127.0.0.1:9", urls={"banking": f"{base_url}/banking/mcp"})
        try:
            assert connector.url("banking") == f"{base_url}/banking/mcp"
            assert connector.url("profile") == "http://127.0.0.1:9/profile/mcp"
            assert (await connector.call("banking", "get_accounts", HH, **how())).data
        finally:
            await connector.aclose()


# ---- the real gateways service over HTTP ---------------------------------------------------------


@asynccontextmanager
async def gateways_service(data_dir):
    """The real gateways ASGI app on a local port, as Compose runs it."""
    from fullbook_gateways.app import create_app

    port = free_port()
    server = uvicorn.Server(
        uvicorn.Config(create_app(data_dir, 20261215, "2026-12-15"), host="127.0.0.1", port=port, log_level="error")
    )
    task = asyncio.create_task(server.serve())
    try:
        for _ in range(400):
            if server.started:
                break
            await asyncio.sleep(0.02)
        assert server.started, "the gateways service did not start"
        yield f"http://127.0.0.1:{port}"
    finally:
        server.should_exit = True
        await task


async def test_the_executor_reaches_the_real_gateways_over_http(world, tmp_path):
    async with gateways_service(tmp_path / "service-data") as base_url:
        connector = HttpConnector(base_url)
        executor = ToolExecutor(connector, world.audit, world.stores.evidence, plans=world.stores.plans)
        run = world.run()
        await world.checked_plan(run)
        try:
            planner, release = executor.as_actor("agent:planner"), executor.as_actor("system:release")
            assert (await planner.call("banking.get_accounts", {}, run)).data.total_liquid_cash == 214_000
            assert (await planner.call("banking.get_cash_flow_summary", {}, run)).data.household_id == "HH-0007"
            projection = await planner.call("planning.project_plan", {"invest_amount": 105_000}, run)
            assert projection.data.projection_id.startswith("PRJ-") and projection.evidence
            draft = await release.call(
                "drafts.create_plan_draft",
                {"version": 1, "title": "Plan", "body_markdown": "# Plan", "idempotency_key": "http"},
                run,
            )
            assert draft.data.status == "draft"
            # One connection for each gateway used, however many calls were made.
            assert connector.connections_opened == 3

            # The service refuses a caller the app did not sign for, by itself.
            stranger = HttpConnector(base_url, caller_key="not-the-shared-key")
            try:
                with pytest.raises(ToolCallError) as failed:
                    await stranger.call("banking", "get_accounts", HH, **how())
                assert failed.value.cause == "refused"
            finally:
                await stranger.aclose()
        finally:
            await connector.aclose()


async def test_the_demo_reset_needs_the_admin_secret(world, tmp_path, monkeypatch):
    """The reset is the one call to the gateways that is not a tool call. Only the reset job makes it."""
    import httpx
    from pydantic import SecretStr

    from fullbook.config import get_settings
    from fullbook.jobs.reset import reset_gateways

    async with gateways_service(tmp_path / "service-data") as base_url:
        connector = HttpConnector(base_url)
        executor = ToolExecutor(connector, world.audit, world.stores.evidence, plans=world.stores.plans)
        run = world.run()
        await world.checked_plan(run)
        release = executor.as_actor("system:release")
        arguments = {"version": 1, "title": "Plan", "body_markdown": "# Plan", "idempotency_key": "reset"}
        try:
            draft = (await release.call("drafts.create_plan_draft", arguments, run)).data

            # In this process the app and the gateways read the same variable, so the
            # app's own copy of the secret is changed here, not the variable.
            settings = get_settings()
            monkeypatch.setattr(settings, "gateways_admin_secret", SecretStr("a-secret-the-gateways-do-not-hold"))
            with pytest.raises(httpx.HTTPStatusError) as refused:
                await reset_gateways(base_url)
            assert refused.value.response.status_code == 401
            assert (await release.call("drafts.get_draft", {"draft_id": draft.draft_id}, run)).data  # still there

            monkeypatch.setattr(settings, "gateways_admin_secret", SecretStr("test-admin-secret"))
            await reset_gateways(base_url)
            with pytest.raises(ToolCallError, match="No draft with id"):
                await release.call("drafts.get_draft", {"draft_id": draft.draft_id}, run)
        finally:
            await connector.aclose()


def test_compose_does_not_publish_the_gateways_port_by_default():
    """Only the app reaches the gateways. The debug override file is the one way to open the port."""
    from pathlib import Path

    import yaml

    root = Path(__file__).resolve().parents[2]
    gateways = yaml.safe_load((root / "compose.yaml").read_text(encoding="utf-8"))["services"]["gateways"]
    assert "ports" not in gateways and gateways["expose"] == ["8100"]
    debug = yaml.safe_load((root / "compose.debug.yaml").read_text(encoding="utf-8"))["services"]
    assert debug == {"gateways": {"ports": ["127.0.0.1:8100:8100"]}}  # the host's loopback only
