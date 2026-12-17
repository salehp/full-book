"""Transport: how a tool call reaches an MCP server.

Nothing in the app uses a connector directly. Every call comes from the
executor (executor.py), which has already checked scope, guards and budget.

What the transport does:
- keeps one long-lived MCP client for each gateway, so a call does not pay for
  a new connection and a new MCP handshake;
- signs a short-lived caller token for every call and sends it in the request's
  `_meta` block, so the gateway knows who is calling and can refuse and log;
- gives every call a timeout, taken from the tool's spec;
- tries a call a second time only when the spec says the tool is safe to retry,
  and only when the gateway could not be reached or did not answer in time;
- reports what really went wrong: `ToolCallError.cause` tells a tool's own
  error from a timeout, an unreachable gateway and a fault on this side.

THE CALLER TOKEN IS A SHARED-KEY SCHEME. The app and the gateways hold the same
key (CALLER_SIGNING_KEY). The gateway can tell that the app signed the token.
It cannot tell which agent inside the app made the call: the app asserts the
actor, the run and the household, and the gateway believes the app. A
production build would use an identity for each agent and each person from the
organisation's identity provider: OAuth 2.1 access tokens with a scope per tool, or
workload identities over mutual TLS, checked at an MCP gateway in front of the
servers, with asymmetric keys that are rotated.
"""

from __future__ import annotations

import asyncio
import base64
import contextlib
import hashlib
import hmac
import json
import time
from dataclasses import dataclass
from typing import Any, Protocol

import anyio
import httpx2
from fastmcp import Client, FastMCP
from fastmcp.exceptions import ToolError
from mcp.shared.exceptions import MCPError
from mcp_types import REQUEST_TIMEOUT

from fullbook.config import get_settings
from fullbook.domain.errors import ToolCallError
from fullbook.domain.gateway_types import ToolEnvelope

# The key in the MCP request's `_meta` block that holds the caller token.
CALLER_META_KEY = "fullbook/caller"
# A second try waits this long first, and happens at most once.
RETRY_WAIT_SECONDS = 0.2
RETRYABLE = ("unreachable", "timeout")


@dataclass(frozen=True)
class Caller:
    """Who a call is made for. The executor fills this in; a caller cannot set it."""

    actor: str
    run_id: str
    household_id: str | None = None  # the one household this call may touch, when the tool takes one
    user_id: str | None = None  # the person the work belongs to, when there is one


def sign_caller_token(caller: Caller, tool_name: str, key: str, lifetime_seconds: int, now: float | None = None) -> str:
    """`base64url(json) + "." + base64url(hmac_sha256(json, key))`, the format the gateways verify.

    The token names one tool and one household, and lasts about a minute, so a
    token that leaks is of little use.
    """
    issued = time.time() if now is None else now
    body = json.dumps(
        {
            "actor": caller.actor,
            "run_id": caller.run_id,
            "household_id": caller.household_id,
            "user_id": caller.user_id,
            "tool": tool_name,
            "exp": int(issued) + lifetime_seconds,
        },
        sort_keys=True,
        separators=(",", ":"),
    ).encode("utf-8")
    signature = hmac.new(key.encode("utf-8"), body, hashlib.sha256).digest()

    def b64(raw: bytes) -> str:
        return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")

    return f"{b64(body)}.{b64(signature)}"


class Connector(Protocol):
    async def call(
        self,
        domain: str,
        tool: str,
        arguments: dict[str, Any],
        *,
        caller: Caller,
        timeout: float,
        retry: bool = False,
    ) -> ToolEnvelope: ...

    async def aclose(self) -> None: ...


def _envelope(domain: str, tool: str, result: Any) -> ToolEnvelope:
    payload = result.structured_content if result.structured_content is not None else result.data
    # A tool that returns a bare value is wrapped by FastMCP as {"result": ...}.
    if isinstance(payload, dict) and set(payload) == {"result"} and isinstance(payload["result"], dict):
        payload = payload["result"]
    try:
        return ToolEnvelope.model_validate(payload)
    except ValueError as exc:
        raise ToolCallError(domain, tool, "the gateway did not return {data, evidence}", cause="bad_result") from exc


class _McpConnector:
    """What the two connectors share: the caller token, the timeout, the retry and the error report."""

    def __init__(self, caller_key: str | None = None) -> None:
        self._caller_key = caller_key

    def _key(self) -> str:
        if self._caller_key is not None:
            return self._caller_key
        return get_settings().caller_signing_key.get_secret_value()

    async def _client(self, domain: str, tool: str) -> Client:
        raise NotImplementedError

    async def _done(self, domain: str, client: Client, failed: bool) -> None:
        """Called after each call. `failed` is true when the connection may be broken."""

    async def call(
        self,
        domain: str,
        tool: str,
        arguments: dict[str, Any],
        *,
        caller: Caller,
        timeout: float,
        retry: bool = False,
    ) -> ToolEnvelope:
        attempts = 2 if retry else 1
        for attempt in range(1, attempts + 1):
            try:
                return await self._call_once(domain, tool, arguments, caller, timeout)
            except ToolCallError as exc:
                if attempt == attempts or exc.cause not in RETRYABLE:
                    raise
                await asyncio.sleep(RETRY_WAIT_SECONDS)
        raise AssertionError("unreachable")  # pragma: no cover

    async def _call_once(
        self, domain: str, tool: str, arguments: dict[str, Any], caller: Caller, timeout: float
    ) -> ToolEnvelope:
        token = sign_caller_token(caller, f"{domain}.{tool}", self._key(), get_settings().caller_token_lifetime_seconds)
        client = await self._client(domain, tool)
        broken = True
        try:
            result = await client.call_tool(tool, arguments, timeout=timeout, meta={CALLER_META_KEY: token})
            broken = False
        except ToolError as exc:
            # The server answered. The tool itself failed, or the server refused the caller.
            broken = False
            message = str(exc)
            refused = message.startswith("Caller refused")
            raise ToolCallError(domain, tool, message, cause="refused" if refused else "tool") from exc
        except MCPError as exc:
            if exc.code == REQUEST_TIMEOUT:
                raise ToolCallError(
                    domain, tool, f"the {domain} gateway did not answer within {timeout:g} seconds", cause="timeout"
                ) from exc
            raise ToolCallError(
                domain,
                tool,
                f"the {domain} gateway answered with a protocol error: {exc.error.message}",
                cause="protocol",
            ) from exc
        except _CONNECTION_ERRORS as exc:
            raise ToolCallError(
                domain, tool, f"could not reach the {domain} gateway: {type(exc).__name__}: {exc}", cause="unreachable"
            ) from exc
        except Exception as exc:
            # Not the network and not the tool: a fault on this side. Say so, with its type.
            raise ToolCallError(
                domain,
                tool,
                f"the call failed before it reached the {domain} gateway: {type(exc).__name__}: {exc}",
                cause="client",
            ) from exc
        finally:
            await self._done(domain, client, broken)
        return _envelope(domain, tool, result)


# Errors that mean the connection failed, not the tool. The MCP client is built on httpx2 and anyio.
_CONNECTION_ERRORS = (
    ConnectionError,
    OSError,
    TimeoutError,
    httpx2.TransportError,
    anyio.ClosedResourceError,
    anyio.BrokenResourceError,
    anyio.EndOfStream,
)


class HttpConnector(_McpConnector):
    """Calls the gateways over HTTP, with one long-lived MCP client for each gateway.

    A gateway is at `{base_url}/{name}/mcp` unless `urls` names another address
    for it. That is how an MCP server in front of an existing system would be
    attached: give it a name, an address here, and specs in the catalogue.
    """

    def __init__(self, base_url: str, caller_key: str | None = None, urls: dict[str, str] | None = None) -> None:
        super().__init__(caller_key)
        self._base_url = base_url.rstrip("/")
        self._urls = dict(urls or {})
        self._clients: dict[str, Client] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._loop: asyncio.AbstractEventLoop | None = None
        self.connections_opened = 0  # for tests and for a health page

    def url(self, domain: str) -> str:
        return self._urls.get(domain) or f"{self._base_url}/{domain}/mcp"

    async def _client(self, domain: str, tool: str) -> Client:
        loop = asyncio.get_running_loop()
        if self._loop is not loop:
            # A client belongs to the event loop it was opened on. A new loop starts with none.
            self._clients, self._locks, self._loop = {}, {}, loop
        async with self._locks.setdefault(domain, asyncio.Lock()):
            client = self._clients.get(domain)
            if client is not None and client.is_connected():
                return client
            client = Client(self.url(domain))
            try:
                await client.__aenter__()
            except Exception as exc:
                reason = exc.__cause__ or exc
                raise ToolCallError(
                    domain,
                    tool,
                    f"could not reach the {domain} gateway: {type(reason).__name__}: {reason}",
                    cause="unreachable",
                ) from exc
            self._clients[domain] = client
            self.connections_opened += 1
            return client

    async def _done(self, domain: str, client: Client, failed: bool) -> None:
        if failed and self._clients.get(domain) is client:
            # The connection may be broken. Drop it, so the next call opens a new one.
            del self._clients[domain]
            await _close(client)

    async def aclose(self) -> None:
        clients, self._clients = list(self._clients.values()), {}
        for client in clients:
            await _close(client)


async def _close(client: Client) -> None:
    # Closing a broken connection may fail. There is nothing more to do with it.
    with contextlib.suppress(Exception):
        await client.close()


class InMemoryConnector(_McpConnector):
    """Calls FastMCP server objects in this process. For the tests and the evaluations.

    The real servers run with their caller check on, so this signs a caller
    token for each call exactly as the HTTP connector does. In one process
    there is no connection to keep, so each call opens its own client.
    """

    def __init__(self, servers: dict[str, FastMCP], caller_key: str | None = None) -> None:
        super().__init__(caller_key)
        self._servers = servers

    async def _client(self, domain: str, tool: str) -> Client:
        server = self._servers.get(domain)
        if server is None:
            raise ToolCallError(domain, tool, f"there is no {domain} gateway", cause="unreachable")
        client = Client(server)
        await client.__aenter__()
        return client

    async def _done(self, domain: str, client: Client, failed: bool) -> None:
        await _close(client)

    async def aclose(self) -> None:
        return None
