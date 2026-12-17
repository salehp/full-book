"""What more than one node of the plan graph needs.

Load and save the plan, write an audit event at most once, ask the planning
engine for a projection, and save the drafts of a plan version.
"""

from __future__ import annotations

from typing import Any

from fullbook.domain.errors import ToolCallError
from fullbook.domain.gateway_types import Draft, Profile, Projection
from fullbook.domain.models import Plan, Recommendation
from fullbook.domain.runtime import RunContext
from fullbook.governance.policy import R4
from fullbook.tools.executor import ToolDenied
from fullbook.tools.scopes import RELEASE

from ..documents import meeting_invitation, plan_document
from ..runtime import Runtime, now
from ..tools import PLANNER
from .state import PlanRunError, PlanState


class Steps:
    """The base of the node classes. It holds the runtime and the two callers the graph's own code acts as."""

    def __init__(self, runtime: Runtime) -> None:
        self.rt = runtime
        # The two callers this graph's own code acts as. Each handle is made once, here.
        # The planner model's calls go through the same planner scope, in PlannerTools.
        self.planner = runtime.tools.as_actor(PLANNER)
        self.release_code = runtime.tools.as_actor(RELEASE)

    async def _plan(self, state: PlanState) -> Plan:
        plan = await self.rt.stores.plans.get(state["plan_id"])
        if plan is None:
            raise PlanRunError(f"Plan {state['plan_id']} is not in the plan store.")
        return plan

    async def _save(self, plan: Plan) -> Plan:
        return await self.rt.stores.plans.save(plan.model_copy(update={"updated_at": now()}))

    async def _once(
        self, kind: str, run: RunContext, actor: str, payload: dict[str, Any], key: str | None = None
    ) -> None:
        """Write an audit event unless this run already has it.

        The audit log is the record of what has been done, so it is also what
        stops a step that runs twice from being recorded twice.
        """
        for event in await self.rt.stores.audit.for_run(run.run_id):
            if event.kind == kind and (key is None or event.payload.get(key) == payload.get(key)):
                return
        await self.rt.audit.write(kind, run, actor, payload)

    async def _project(self, run: RunContext, recommendation: Recommendation) -> Projection | None:
        """Ask the planning engine for the projection of an accepted recommendation.

        This is code calling the engine, not the model. It runs under the
        planner's scope because that is the scope that may call planning.
        """
        try:
            envelope = await self.planner.call(
                "planning.project_plan",
                {"invest_amount": recommendation.amount, "portfolio_id": recommendation.portfolio_id},
                run,
            )
        except ToolCallError:
            # The plan is still usable without its chart. The failed call and its
            # cause are in the audit log as a `tool.result` row.
            return None
        return Projection.model_validate(envelope.data)

    async def _create_drafts(self, run: RunContext, plan: Plan, profile: Profile) -> Plan:
        """Save the drafts for this plan version. The same version always gives the same drafts."""
        bank = self.rt.settings.bank_name
        key = f"{plan.plan_id}:v{plan.version}"
        envelope = await self.release_code.call(
            "drafts.create_plan_draft",
            {
                "plan_id": plan.plan_id,
                "version": plan.version,
                "title": f"Financial plan for {plan.household_name}",
                "body_markdown": plan_document(plan, bank),
                "idempotency_key": f"{key}:plan",
            },
            run,
        )
        document = Draft.model_validate(envelope.data)
        await self._once(
            "draft.created",
            run,
            RELEASE,
            {"kind": "plan", "draft_id": document.draft_id, "version": plan.version},
            key="draft_id",
        )
        invite_id: str | None = None
        try:
            envelope = await self.release_code.call(
                "drafts.create_meeting_invite_draft",
                {
                    "plan_id": plan.plan_id,
                    "version": plan.version,
                    "household_id": plan.household_id,
                    "body_markdown": meeting_invitation(plan, profile, bank),
                    "idempotency_key": f"{key}:meeting_invite",
                },
                run,
            )
        except ToolDenied as exc:
            # Rule R4: the customer opted out. The executor refused the call and
            # wrote `tool.denied`. The plan stays without an invitation. A refusal
            # by any other rule is not expected here, and stops the step.
            if exc.rule_id != R4:
                raise
        else:
            invite = Draft.model_validate(envelope.data)
            invite_id = invite.draft_id
            await self._once(
                "draft.created",
                run,
                RELEASE,
                {"kind": "meeting_invite", "draft_id": invite.draft_id, "version": plan.version},
                key="draft_id",
            )
        return plan.model_copy(update={"draft_id": document.draft_id, "invite_draft_id": invite_id})
