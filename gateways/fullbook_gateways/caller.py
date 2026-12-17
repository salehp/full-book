"""Caller tokens: who is calling a gateway tool.

The app signs a short-lived token for every tool call and sends it in the MCP
request's `_meta` block under `fullbook/caller`. Every server checks it before
the tool runs, refuses a call without a valid one, and logs who called.

Format: `base64url(json) + "." + base64url(hmac_sha256(json, key))`, the same
as an approval token. The JSON is
`{"actor", "run_id", "household_id", "user_id", "tool", "exp"}`:

- `actor`         the agent, the system code or the person, for example `agent:planner`
- `run_id`        the run the call belongs to
- `household_id`  the one household this call may touch: the one in the arguments, or else
                  the household of the run. Null when there is neither
- `user_id`       the person the work belongs to, or null for the overnight job
- `tool`          the one tool this token is for, for example `banking.get_accounts`
- `exp`           a Unix time, a few seconds after the token was signed

What the server checks, on its own side of the wire:
1. the signature and the expiry;
2. the token is for this tool, so a token cannot be replayed on another tool;
3. a `household_id` argument is the household the token names;
4. a tool that writes is called by an actor that may write here.

THIS IS A SHARED-KEY SCHEME. The app and the gateways hold the same secret
(CALLER_SIGNING_KEY), so a gateway can tell that the app signed the token. It
cannot tell which agent inside the app really made the call: the app asserts
that. Anyone who holds the key can sign as anyone. A production build would
give each agent and each person its own identity from the organisation's
identity provider (OAuth 2.1 access tokens with a scope per tool, or SPIFFE workload
identities over mutual TLS), verified at an MCP gateway in front of the
servers, with keys that are asymmetric, rotated and never in a default.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from typing import Any

from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import Middleware, MiddlewareContext

from .tokens import TokenError, sign_payload, verify_payload

META_KEY = "fullbook/caller"
REQUIRED_FIELDS = ("actor", "run_id", "tool", "exp")
# The only actor that may call a tool that writes. It is plain code in the app, not a model.
WRITERS = frozenset({"system:release"})
# A token lives this long by default. One call takes well under a second.
DEFAULT_LIFETIME_SECONDS = 60

log = logging.getLogger("fullbook_gateways.calls")


class CallerRefused(PermissionError):
    """The caller token is missing or does not allow this call."""


@dataclass(frozen=True)
class Caller:
    actor: str
    run_id: str
    tool: str
    household_id: str | None = None
    user_id: str | None = None


def sign_caller(
    *,
    actor: str,
    run_id: str,
    tool: str,
    key: str,
    household_id: str | None = None,
    user_id: str | None = None,
    lifetime_seconds: int = DEFAULT_LIFETIME_SECONDS,
    now: float | None = None,
) -> str:
    """Sign a caller token. The app has its own copy of this; the tests here use this one."""
    issued = time.time() if now is None else now
    return sign_payload(
        {
            "actor": actor,
            "run_id": run_id,
            "household_id": household_id,
            "user_id": user_id,
            "tool": tool,
            "exp": int(issued) + lifetime_seconds,
        },
        key,
    )


def verify_caller(
    token: Any,
    key: str,
    *,
    tool: str,
    arguments: dict[str, Any] | None = None,
    writes: bool = False,
    now: float | None = None,
) -> Caller:
    """The caller, if the token allows this call. Raises CallerRefused otherwise."""
    if not token:
        raise CallerRefused("The call carries no caller token.")
    try:
        claims = verify_payload(token, key, REQUIRED_FIELDS, now=now, what="caller token")
    except TokenError as exc:
        raise CallerRefused(str(exc)) from None
    actor, run_id = claims["actor"], claims["run_id"]
    if not isinstance(actor, str) or not actor or not isinstance(run_id, str) or not run_id:
        raise CallerRefused("The caller token does not name an actor and a run.")
    if claims["tool"] != tool:
        raise CallerRefused(f"The caller token is for {claims['tool']}, not for {tool}.")
    household = claims.get("household_id")
    asked = (arguments or {}).get("household_id")
    if asked is not None and asked != household:
        raise CallerRefused("The caller token is for a different household.")
    if writes and actor not in WRITERS:
        raise CallerRefused(f"{actor} may not call a tool that writes.")
    return Caller(actor=actor, run_id=run_id, tool=tool, household_id=household, user_id=claims.get("user_id"))


class CallerCheck(Middleware):
    """Runs before every tool of one server. No valid caller token, no call."""

    def __init__(self, domain: str, key: Callable[[], str], writers: Iterable[str] = ()) -> None:
        self._domain = domain
        self._key = key  # read on every call, so a changed key is picked up
        self._writers = frozenset(writers)  # the names of this server's tools that write

    async def on_call_tool(self, context: MiddlewareContext, call_next):
        name = context.message.name
        tool = f"{self._domain}.{name}"
        request = context.fastmcp_context.request_context if context.fastmcp_context else None
        meta = (request.meta if request is not None else None) or {}
        try:
            caller = verify_caller(
                meta.get(META_KEY),
                self._key(),
                tool=tool,
                arguments=context.message.arguments,
                writes=name in self._writers,
            )
        except CallerRefused as exc:
            log.warning("refused tool=%s reason=%s", tool, exc)
            raise ToolError(f"Caller refused. {exc}") from None
        log.info(
            "call tool=%s actor=%s user=%s run=%s household=%s",
            tool,
            caller.actor,
            caller.user_id or "-",
            caller.run_id,
            caller.household_id or "-",
        )
        return await call_next(context)
