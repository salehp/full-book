"""Starts plan runs, carries an advisor's decision into the graph, and records a failure."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from langgraph.types import Command

from fullbook.domain.models import EditValidationResponse, Lane, Plan, PlanStatus, RunInfo
from fullbook.domain.runtime import RunContext
from fullbook.model.factory import SCRIPTED
from fullbook.telemetry import span
from fullbook.tools.executor import ToolDenied

from ..runtime import ModelCallDenied, Runtime, new_run_id, now
from ..tools import PLANNER
from .graph import build_plan_graph
from .state import AdvisorDecision, DecisionOutcome, PlanRunError

log = logging.getLogger("fullbook.agents.plan_graph")


class PlanRunner:
    """Starts plan runs and carries an advisor's decision into the graph."""

    def __init__(self, runtime: Runtime) -> None:
        self._rt = runtime
        self.graph = build_plan_graph(runtime)
        self._tasks: set[asyncio.Task] = set()
        self._locks: dict[str, asyncio.Lock] = {}

    @staticmethod
    def _config(run_id: str) -> dict[str, Any]:
        return {"configurable": {"thread_id": run_id}}

    async def create_run(
        self,
        household_id: str,
        household_name: str | None = None,
        provider: str | None = None,
        started_by: str | None = None,
    ) -> RunInfo:
        """Record a new run and its empty plan. Nothing has been read yet.

        `started_by` is the user who asked for the run. The overnight job leaves it empty.
        """
        provider = self._rt.provider(provider)
        started = now()
        run = RunInfo(
            run_id=new_run_id(),
            kind="plan",
            plan_id=await self._rt.stores.plans.next_plan_id(household_id),
            household_id=household_id,
            status="running",
            mode="scripted" if provider == SCRIPTED else "live",
            started_at=started,
            started_by=started_by,
        )
        await self._rt.stores.plans.save(
            Plan(
                plan_id=run.plan_id or "",
                household_id=household_id,
                household_name=household_name or household_id,
                run_id=run.run_id,
                status=PlanStatus.drafting,
                lane=Lane.fast,  # a placeholder until `route` decides
                headline="The plan is being prepared",
                model=self._rt.model_info(provider),
                created_at=started,
                updated_at=started,
            )
        )
        return await self._rt.stores.runs.save(run)

    async def execute(self, run: RunInfo) -> Plan:
        """Run the graph until it waits for the advisor. A failure is recorded; it is never raised."""
        stores = self._rt.stores
        ctx = RunContext(run_id=run.run_id, plan_id=run.plan_id, household_id=run.household_id, user_id=run.started_by)
        plan = await stores.plans.get(run.plan_id or "")
        assert plan is not None, "create_run saves the plan before the run starts"
        # One trace span for the run, up to the point where it waits for the advisor.
        with span("plan.run", ctx, {"fullbook.run.mode": run.mode}) as current:
            try:
                await self._rt.audit.write(
                    "run.started",
                    ctx,
                    PLANNER,
                    {"kind": "plan", "household_name": plan.household_name, "mode": run.mode},
                )
                await self.graph.ainvoke(
                    {
                        "run_id": run.run_id,
                        "plan_id": plan.plan_id,
                        "household_id": plan.household_id,
                        "provider": plan.model.provider,
                        "started_by": run.started_by,
                    },
                    self._config(run.run_id),
                )
            except Exception as exc:  # the run must end in a recorded state, whatever went wrong
                log.exception("plan run %s failed", run.run_id)
                # A refusal by the budget or the kill switch is reported in its own words.
                plain = isinstance(exc, (PlanRunError, ToolDenied, ModelCallDenied))
                message = str(exc) if plain else f"{type(exc).__name__}: {exc}"
                await self._fail(run, message)
                current.set_attribute("fullbook.run.failed", True)
        stored = await stores.plans.get(plan.plan_id)
        assert stored is not None
        return stored

    async def _fail(self, run: RunInfo, message: str) -> None:
        stores = self._rt.stores
        ctx = RunContext(run_id=run.run_id, plan_id=run.plan_id, household_id=run.household_id, user_id=run.started_by)
        plan = await stores.plans.get(run.plan_id or "")
        if plan is not None:
            await stores.plans.save(plan.model_copy(update={"status": PlanStatus.failed, "updated_at": now()}))
        await self._rt.audit.write("run.failed", ctx, PLANNER, {"error": message})
        await stores.runs.save(run.model_copy(update={"status": "failed", "finished_at": now()}))

    def start(self, run: RunInfo) -> None:
        """Run in the background. The caller follows it through the audit events."""
        task = asyncio.create_task(self.execute(run))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def prepare(
        self,
        household_id: str,
        household_name: str | None = None,
        provider: str | None = None,
        started_by: str | None = None,
    ) -> Plan:
        """Create a run and wait for it to reach the advisor (or fail)."""
        return await self.execute(await self.create_run(household_id, household_name, provider, started_by))

    async def decide(self, plan_id: str, decision: AdvisorDecision) -> DecisionOutcome:
        """Resume the plan's graph with an advisor's decision.

        If the graph is not waiting, nothing runs. If an earlier release
        stopped half way, it carries on with the decision already stored.
        """
        stores = self._rt.stores
        async with self._locks.setdefault(plan_id, asyncio.Lock()):
            plan = await stores.plans.get(plan_id)
            if plan is None:
                raise KeyError(plan_id)
            config = self._config(plan.run_id)
            waiting_at = (await self.graph.aget_state(config)).next
            ctx = RunContext(
                run_id=plan.run_id, plan_id=plan.plan_id, household_id=plan.household_id, user_id=decision.user.user_id
            )
            # The decision is a second trace for the same run. The run id on the span links the two.
            with span("plan.decide", ctx, {"fullbook.decision": decision.decision}) as current:
                if "release" in waiting_at:
                    state = await self.graph.ainvoke(None, config)
                elif "await_approval" in waiting_at:
                    state = await self.graph.ainvoke(Command(resume=decision.model_dump(mode="json")), config)
                else:
                    return DecisionOutcome("not_waiting", plan)
                current.set_attribute("fullbook.decision.outcome", state.get("outcome") or "not_waiting")
            plan = await stores.plans.get(plan_id)
            assert plan is not None
            refusal = state.get("refusal")
            return DecisionOutcome(
                status=state.get("outcome") or "not_waiting",
                plan=plan,
                refusal=EditValidationResponse.model_validate(refusal) if refusal else None,
                error=state.get("error"),
            )

    async def fail_interrupted_runs(self) -> int:
        """Mark runs that a restart cut short. Called once when the service starts."""
        interrupted = await self._rt.stores.runs.list_runs(kind="plan", status="running")
        for run in interrupted:
            await self._fail(run, "The service restarted while this run was in progress.")
        return len(interrupted)

    async def stop(self) -> None:
        """Cancel background runs. Called on shutdown and before a demo reset."""
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        self._tasks.clear()
