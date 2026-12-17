"""In-memory stores for unit tests. Same behaviour as the Postgres stores."""

from __future__ import annotations

from datetime import UTC, datetime

from fullbook.domain.gateway_types import Evidence
from fullbook.domain.models import Approval, AskAnswer, AuditEvent, Insight, Plan, RunInfo
from fullbook.domain.runtime import NewAuditEvent

from .protocols import Stores


def plan_id_for(household_id: str, n: int) -> str:
    """PLAN-0007-1 for the first plan of HH-0007."""
    return f"PLAN-{household_id.removeprefix('HH-')}-{n}"


class MemoryPlanStore:
    def __init__(self) -> None:
        self._plans: dict[str, Plan] = {}

    async def save(self, plan: Plan) -> Plan:
        self._plans[plan.plan_id] = plan.model_copy(deep=True)
        return plan

    async def get(self, plan_id: str) -> Plan | None:
        plan = self._plans.get(plan_id)
        return plan.model_copy(deep=True) if plan else None

    async def get_by_run(self, run_id: str) -> Plan | None:
        for plan in self._plans.values():
            if plan.run_id == run_id:
                return plan.model_copy(deep=True)
        return None

    async def list_plans(self, household_id: str | None = None, statuses: list[str] | None = None) -> list[Plan]:
        plans = [
            p.model_copy(deep=True)
            for p in self._plans.values()
            if (household_id is None or p.household_id == household_id)
            and (statuses is None or p.status.value in statuses)
        ]
        return sorted(plans, key=lambda p: (p.created_at, p.plan_id), reverse=True)

    async def latest_for_household(self, household_id: str) -> Plan | None:
        plans = await self.list_plans(household_id=household_id)
        return plans[0] if plans else None

    async def next_plan_id(self, household_id: str) -> str:
        existing = sum(1 for p in self._plans.values() if p.household_id == household_id)
        return plan_id_for(household_id, existing + 1)

    async def count(self) -> int:
        return len(self._plans)


class MemoryRunStore:
    def __init__(self) -> None:
        self._runs: dict[str, RunInfo] = {}

    async def save(self, run: RunInfo) -> RunInfo:
        self._runs[run.run_id] = run.model_copy(deep=True)
        return run

    async def get(self, run_id: str) -> RunInfo | None:
        run = self._runs.get(run_id)
        return run.model_copy(deep=True) if run else None

    async def list_runs(self, kind: str | None = None, status: str | None = None) -> list[RunInfo]:
        runs = [
            r.model_copy(deep=True)
            for r in self._runs.values()
            if (kind is None or r.kind == kind) and (status is None or r.status == status)
        ]
        return sorted(runs, key=lambda r: (r.started_at, r.run_id), reverse=True)


class MemoryInsightStore:
    def __init__(self) -> None:
        self._insights: dict[str, Insight] = {}

    async def save(self, insight: Insight) -> Insight:
        self._insights[insight.insight_id] = insight.model_copy(deep=True)
        return insight

    async def get(self, insight_id: str) -> Insight | None:
        insight = self._insights.get(insight_id)
        return insight.model_copy(deep=True) if insight else None

    async def list_insights(self, household_id: str | None = None) -> list[Insight]:
        insights = [
            i.model_copy(deep=True)
            for i in self._insights.values()
            if household_id is None or i.household_id == household_id
        ]
        return sorted(insights, key=lambda i: (-i.score, i.insight_id))

    async def link_plan(self, household_id: str, plan_id: str) -> None:
        for insight in self._insights.values():
            if insight.household_id == household_id:
                insight.plan_id = plan_id


class MemoryApprovalStore:
    def __init__(self) -> None:
        self._by_plan: dict[str, Approval] = {}

    async def record(self, approval: Approval) -> Approval:
        stored = self._by_plan.setdefault(approval.plan_id, approval.model_copy(deep=True))
        return stored.model_copy(deep=True)

    async def get_for_plan(self, plan_id: str) -> Approval | None:
        approval = self._by_plan.get(plan_id)
        return approval.model_copy(deep=True) if approval else None

    async def list_approvals(self) -> list[Approval]:
        return sorted(
            (a.model_copy(deep=True) for a in self._by_plan.values()),
            key=lambda a: (a.created_at, a.approval_id),
        )


class MemoryEvidenceStore:
    def __init__(self) -> None:
        self._by_run: dict[str, dict[str, Evidence]] = {}

    async def add(self, run_id: str, evidence: list[Evidence]) -> None:
        registry = self._by_run.setdefault(run_id, {})
        for item in evidence:
            registry.setdefault(item.ref, item.model_copy())  # insert only: the first value is kept

    async def refs(self, run_id: str) -> set[str]:
        return set(self._by_run.get(run_id, {}))

    async def all(self, run_id: str) -> dict[str, Evidence]:
        return {ref: e.model_copy() for ref, e in self._by_run.get(run_id, {}).items()}

    async def get_many(self, run_id: str, refs: list[str]) -> dict[str, Evidence]:
        registry = self._by_run.get(run_id, {})
        return {ref: registry[ref].model_copy() for ref in refs if ref in registry}


class MemoryAskAnswerStore:
    def __init__(self) -> None:
        self._answers: dict[str, AskAnswer] = {}

    async def save(self, answer: AskAnswer) -> AskAnswer:
        self._answers[answer.answer_id] = answer.model_copy(deep=True)
        return answer

    async def get(self, answer_id: str) -> AskAnswer | None:
        answer = self._answers.get(answer_id)
        return answer.model_copy(deep=True) if answer else None

    async def list_thread(self, thread_id: str) -> list[AskAnswer]:
        answers = [a.model_copy(deep=True) for a in self._answers.values() if a.thread_id == thread_id]
        return sorted(answers, key=lambda a: (a.created_at, a.answer_id))


class MemoryAuditStore:
    """A list that only grows."""

    def __init__(self) -> None:
        self._events: list[AuditEvent] = []

    async def append(self, event: NewAuditEvent) -> AuditEvent:
        stored = AuditEvent(
            event_id=len(self._events) + 1,
            ts=event.ts or datetime.now(UTC),
            **event.model_dump(exclude={"ts"}),
        )
        self._events.append(stored)
        return stored.model_copy(deep=True)

    async def for_run(self, run_id: str, after_event_id: int = 0) -> list[AuditEvent]:
        return [e.model_copy(deep=True) for e in self._events if e.run_id == run_id and e.event_id > after_event_id]

    async def for_plan(self, plan_id: str) -> list[AuditEvent]:
        return [e.model_copy(deep=True) for e in self._events if e.plan_id == plan_id]

    async def recent(self, limit: int = 200) -> list[AuditEvent]:
        return [e.model_copy(deep=True) for e in reversed(self._events[-limit:])] if limit > 0 else []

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
        found: list[AuditEvent] = []
        for event in reversed(self._events):
            if len(found) >= limit:
                break
            if hide_run_id is not None and event.run_id == hide_run_id and event.actor.startswith(hide_actor_prefix):
                continue
            if (
                (actor is None or event.actor == actor)
                and (kind is None or event.kind == kind)
                and (household_id is None or event.household_id == household_id)
                and (plan_id is None or event.plan_id == plan_id)
            ):
                found.append(event.model_copy(deep=True))
        return found

    async def actors_and_kinds(self) -> tuple[list[str], list[str]]:
        return sorted({e.actor for e in self._events}), sorted({e.kind for e in self._events})

    async def count(self, kind: str | None = None) -> int:
        return sum(1 for e in self._events if kind is None or e.kind == kind)


def memory_stores() -> Stores:
    """A fresh set of empty in-memory stores."""
    return Stores(
        plans=MemoryPlanStore(),
        runs=MemoryRunStore(),
        insights=MemoryInsightStore(),
        approvals=MemoryApprovalStore(),
        evidence=MemoryEvidenceStore(),
        ask_answers=MemoryAskAnswerStore(),
        audit=MemoryAuditStore(),
    )
