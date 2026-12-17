"""Shared fixtures. Unit tests use in-memory stores and the real gateway servers, in this process.

There is no fake of the gateways. The `world` fixture drives the six real MCP
servers from `gateways/` over a private copy of the generated data, so a test
of the policy or of the tool executor holds for the servers' real data, their
real caller check and their real token check.
"""

from __future__ import annotations

import dataclasses
import os
from dataclasses import dataclass, field
from typing import Any

import pytest

from fullbook.domain.gateway_types import ToolEnvelope
from fullbook.domain.models import CheckerVerdict
from fullbook.domain.runtime import RunContext
from fullbook.governance.audit import AuditWriter
from fullbook.governance.policy import PolicyContext
from fullbook.stores import Stores, memory_stores
from fullbook.tools.executor import ToolExecutor
from fullbook.tools.transport import Caller, Connector, InMemoryConnector

SIGNING_KEY = "test-signing-key"
CALLER_KEY = "test-caller-key"
ADMIN_SECRET = "test-admin-secret"


@pytest.fixture(autouse=True)
def _fixed_settings(monkeypatch: pytest.MonkeyPatch):
    """Tests never depend on the developer's environment."""
    from fullbook.config import get_settings

    for name in (
        "MODEL_PROVIDER",
        "MODEL_NAME",
        "CHECKER_MODEL_PROVIDER",
        "CHECKER_MODEL_NAME",
        "ANTHROPIC_API_KEY",
        "DATABASE_URL",
        "ADMIN_DATABASE_URL",
        "AGENT_TOOLS_ENABLED",
        "DISABLED_TOOLS",
        "RUN_MAX_TOOL_CALLS",
        "RUN_MAX_MODEL_CALLS",
        "GATEWAY_URLS",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("AS_OF_DATE", "2026-12-15")
    # The app and the in-process gateway servers read the same variables, as they do in Compose.
    monkeypatch.setenv("APPROVAL_SIGNING_KEY", SIGNING_KEY)
    monkeypatch.setenv("CALLER_SIGNING_KEY", CALLER_KEY)
    monkeypatch.setenv("GATEWAYS_ADMIN_SECRET", ADMIN_SECRET)
    get_settings.cache_clear()
    yield
    get_settings.cache_clear()


class Recording:
    """A connector that keeps what reached the gateways: (domain, tool, arguments, caller) for each call."""

    def __init__(self, inner: Connector) -> None:
        self._inner = inner
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.callers: list[Caller] = []
        self.how: list[dict[str, Any]] = []  # the timeout and the retry flag of each call

    async def call(self, domain: str, tool: str, arguments: dict[str, Any], **how: Any) -> ToolEnvelope:
        self.calls.append((domain, tool, dict(arguments)))
        self.callers.append(how["caller"])
        self.how.append(how)
        return await self._inner.call(domain, tool, arguments, **how)

    async def aclose(self) -> None:
        await self._inner.aclose()


@dataclass
class World:
    stores: Stores
    connector: Recording
    tools: ToolExecutor
    audit: AuditWriter
    _plans: set[str] = field(default_factory=set)

    def run(self, household_id: str = "HH-0007", run_id: str | None = None) -> RunContext:
        number = household_id.removeprefix("HH-")
        return RunContext(run_id=run_id or f"run-{number}", plan_id=f"PLAN-{number}-1", household_id=household_id)

    def policy(self, run: RunContext, **changes: Any) -> PolicyContext:
        """The policy context for a run, with some fields changed, for example `as_of_date`."""
        return dataclasses.replace(self.tools.policy_context(run), **changes)

    async def checked_plan(self, run: RunContext, version: int = 1, checked: bool = True):
        """Store a plan for the run, as the check step leaves it. A draft can only be made of such a plan."""
        from .factories import make_plan

        verdict = CheckerVerdict(passed=True, statements_checked=1, statements_dropped=0, notes=[]) if checked else None
        plan = make_plan(run.plan_id or "", run.household_id or "", run.run_id, version=version, checker=verdict)
        return await self.stores.plans.save(plan)


@pytest.fixture
def world(tmp_path) -> World:
    from .test_agents_support import gateway_servers

    stores = memory_stores()
    connector = Recording(InMemoryConnector(gateway_servers(tmp_path)))
    audit = AuditWriter(stores.audit)
    return World(
        stores=stores,
        connector=connector,
        tools=ToolExecutor(connector, audit, stores.evidence, plans=stores.plans),
        audit=audit,
    )


def pytest_collection_modifyitems(config: pytest.Config, items: list[pytest.Item]) -> None:
    if os.environ.get("TEST_DATABASE_URL"):
        return
    skip = pytest.mark.skip(
        reason="TEST_DATABASE_URL is not set. Start the test Postgres container (see tests/test_postgres.py) "
        "and set it to run these tests."
    )
    for item in items:
        if "postgres" in item.keywords:
            item.add_marker(skip)
