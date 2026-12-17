"""Builders shared by the agent and API tests. There are no tests in this file.

The tests drive the real gateway servers from `gateways/` in this process, over
the real generated data, with the scripted model. Nothing touches the network.
"""

from __future__ import annotations

import shutil
import tempfile
from pathlib import Path
from typing import Any

from fastmcp import FastMCP

from fullbook.agents.plan_graph import AdvisorDecision
from fullbook.agents.runtime import memory_runtime
from fullbook.agents.service import Agents
from fullbook.domain.gateway_types import ToolEnvelope
from fullbook.domain.models import AuditEvent, Edit, User
from fullbook.domain.runtime import RunContext
from fullbook.tools.transport import Connector, InMemoryConnector, ToolCallError
from fullbook_gateways.servers import build_servers

SEED = 20261215
AS_OF = "2026-12-15"
FIXED = ("HH-0007", "HH-0019", "HH-0023", "HH-0031", "HH-0042")

ADVISOR = User(user_id="advisor-1", name="Maya Okafor", role="advisor", title="Senior Financial Advisor")
SUPERVISOR = User(user_id="supervisor-1", name="Daniel Reyes", role="supervisor", title="Supervising Principal")
NOTE = "Checked the refusals against the customer file."

_seeded: Path | None = None


def gateway_servers(tmp_path: Path) -> dict[str, FastMCP]:
    """The six real gateway servers over a private copy of the generated data.

    The data is generated once for the test session and copied for each test,
    so drafts written by one test are never seen by another.
    """
    global _seeded
    if _seeded is None:
        _seeded = Path(tempfile.mkdtemp(prefix="fullbook-seeded-"))
        build_servers(_seeded, SEED, AS_OF)
    data = tmp_path / "gateway-data"
    shutil.copytree(_seeded, data)
    return build_servers(data, SEED, AS_OF)


def real_agents(tmp_path: Path, connector: Connector | None = None) -> Agents:
    """The agents over in-memory stores and the real gateways."""
    return Agents(memory_runtime(connector or InMemoryConnector(gateway_servers(tmp_path))))


class FailOnce:
    """A connector that fails one chosen call once, then behaves. For half-finished releases."""

    def __init__(self, inner: Connector, tool: str, on_call: int) -> None:
        self._inner = inner
        self._tool = tool
        self._on_call = on_call
        self.calls = 0

    async def call(self, domain: str, tool: str, arguments: dict[str, Any], **how) -> ToolEnvelope:
        if f"{domain}.{tool}" == self._tool:
            self.calls += 1
            if self.calls == self._on_call:
                raise ToolCallError(domain, tool, "the connection dropped (simulated)")
        return await self._inner.call(domain, tool, arguments, **how)


def shown(plan) -> dict[str, Any]:
    """What the review screen shows of a plan, and so what an approval is bound to."""
    return {"plan_version": plan.version, "draft_ids": [d for d in (plan.draft_id, plan.invite_draft_id) if d]}


def approval(
    plan, *edits: Edit, reason: str | None = None, review_seconds: int = 95, user: User = ADVISOR
) -> AdvisorDecision:
    """An approval of `plan` as it was shown: its version and its drafts."""
    return AdvisorDecision(
        decision="approved", user=user, reason=reason, edits=list(edits), review_seconds=review_seconds, **shown(plan)
    )


def supervisor_approval(plan, *edits: Edit, reason: str | None = NOTE) -> AdvisorDecision:
    """An approval by the supervisor, with a note, as full review needs."""
    return approval(plan, *edits, reason=reason, user=SUPERVISOR)


def rejection(reason: str = "The customer is moving abroad.") -> AdvisorDecision:
    return AdvisorDecision(decision="rejected", user=ADVISOR, reason=reason, review_seconds=30)


def amount_edit(new: float, old: float = 105_000, recommendation_id: str = "REC-1") -> Edit:
    return Edit(recommendation_id=recommendation_id, field="amount", old=old, new=new)


def count(events: list[AuditEvent], kind: str) -> int:
    return sum(1 for e in events if e.kind == kind)


def context(plan) -> RunContext:
    return RunContext(run_id=plan.run_id, plan_id=plan.plan_id, household_id=plan.household_id)
