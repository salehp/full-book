"""What the rest of the app may ask of storage.

Each store has a Postgres implementation (postgres.py) and an in-memory one
(memory.py) with the same behaviour, so unit tests need no database.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Protocol

from fullbook.domain.gateway_types import Evidence
from fullbook.domain.models import Approval, AskAnswer, AuditEvent, Insight, Plan, RunInfo
from fullbook.domain.runtime import NewAuditEvent


class PlanStore(Protocol):
    async def save(self, plan: Plan) -> Plan:
        """Insert the plan, or replace the stored copy with the same plan_id."""

    async def get(self, plan_id: str) -> Plan | None: ...

    async def get_by_run(self, run_id: str) -> Plan | None: ...

    async def list_plans(self, household_id: str | None = None, statuses: list[str] | None = None) -> list[Plan]:
        """Newest first."""

    async def latest_for_household(self, household_id: str) -> Plan | None: ...

    async def next_plan_id(self, household_id: str) -> str:
        """PLAN-<household number>-<n>, where n is one more than the plans already stored."""

    async def count(self) -> int: ...


class RunStore(Protocol):
    async def save(self, run: RunInfo) -> RunInfo:
        """Insert the run, or replace the stored copy with the same run_id."""

    async def get(self, run_id: str) -> RunInfo | None: ...

    async def list_runs(self, kind: str | None = None, status: str | None = None) -> list[RunInfo]:
        """Newest first."""


class InsightStore(Protocol):
    async def save(self, insight: Insight) -> Insight:
        """Insert the insight, or replace the stored copy with the same insight_id."""

    async def get(self, insight_id: str) -> Insight | None: ...

    async def list_insights(self, household_id: str | None = None) -> list[Insight]:
        """Highest score first."""

    async def link_plan(self, household_id: str, plan_id: str) -> None:
        """Point every insight for the household at the plan built from it."""


class ApprovalStore(Protocol):
    async def record(self, approval: Approval) -> Approval:
        """Store the decision for a plan. A plan has one decision: if one is
        already stored, it is returned and nothing is written."""

    async def get_for_plan(self, plan_id: str) -> Approval | None: ...

    async def list_approvals(self) -> list[Approval]:
        """Oldest first."""


class EvidenceStore(Protocol):
    """The evidence registry, one for each run. Insert only: nothing in it is ever changed."""

    async def add(self, run_id: str, evidence: list[Evidence]) -> None:
        """Record facts a tool returned during the run.

        A ref that the run has already recorded keeps its first value. A plan's
        statements were checked against that value, so it must not move.
        """

    async def refs(self, run_id: str) -> set[str]:
        """Every ref the run has read."""

    async def all(self, run_id: str) -> dict[str, Evidence]: ...

    async def get_many(self, run_id: str, refs: list[str]) -> dict[str, Evidence]:
        """The refs that the run has read. Unknown refs are left out."""


class AskAnswerStore(Protocol):
    async def save(self, answer: AskAnswer) -> AskAnswer: ...

    async def get(self, answer_id: str) -> AskAnswer | None: ...

    async def list_thread(self, thread_id: str) -> list[AskAnswer]:
        """Oldest first."""


class AuditStore(Protocol):
    """Append and read. There is no update and no delete, here or in the database."""

    async def append(self, event: NewAuditEvent) -> AuditEvent: ...

    async def for_run(self, run_id: str, after_event_id: int = 0) -> list[AuditEvent]:
        """Oldest first. `after_event_id` lets a live stream ask only for what is new."""

    async def for_plan(self, plan_id: str) -> list[AuditEvent]:
        """Oldest first."""

    async def recent(self, limit: int = 200) -> list[AuditEvent]:
        """Newest first."""

    async def search(
        self,
        *,
        actor: str | None = None,
        kind: str | None = None,
        household_id: str | None = None,
        plan_id: str | None = None,
        hide_run_id: str | None = None,
        hide_actor_prefix: str = "",
        limit: int = 200,
    ) -> list[AuditEvent]:
        """The newest rows of the whole log that match, newest first.

        Each filter that is given must match exactly. With `hide_run_id`, the
        rows of that run whose actor starts with `hide_actor_prefix` are left
        out. The filters are applied before the limit, so a row is found
        however many rows were written after it.
        """

    async def actors_and_kinds(self) -> tuple[list[str], list[str]]:
        """Every actor and every kind the log holds, each list sorted."""

    async def count(self, kind: str | None = None) -> int: ...


@dataclass(frozen=True)
class Stores:
    plans: PlanStore
    runs: RunStore
    insights: InsightStore
    approvals: ApprovalStore
    evidence: EvidenceStore
    ask_answers: AskAnswerStore
    audit: AuditStore
