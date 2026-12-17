"""The six nodes that prepare a plan and stop for the advisor.

    gather -> plan -> check -> route -> draft -> await_approval

Each one loads the plan, does its step and saves the plan.
"""

from __future__ import annotations

from langchain_core.messages import HumanMessage, ToolMessage
from langgraph.types import interrupt

from fullbook.domain.gateway_types import Profile
from fullbook.domain.models import Plan
from fullbook.governance.evidence import (
    apply_checker_verdicts,
    check_figures,
    check_plan,
    checker_verdict,
    plan_statements,
    without_statements,
)
from fullbook.governance.policy import CreateMeetingInvite, ProposeRecommendation, customer_is_vulnerable, decide
from fullbook.model.factory import get_chat_model
from fullbook.model.prompts import checker_messages, planner_messages
from fullbook.model.schemas import CheckerReport, PlannerBrief
from fullbook.tools.scopes import CHECKER, RELEASE

from ..records import balance_sheet, read_household
from ..runtime import structured_model
from ..tools import PLANNER, POLICY, PlannerTools
from .state import PlanRunError, PlanState, lane_for, run_context
from .steps import Steps

MAX_PLANNER_TURNS = 12
NUDGE = "Carry on with the tools. When the plan is complete, call finish."


class PrepareNodes(Steps):
    # ---- 1. gather ---------------------------------------------------------

    async def gather(self, state: PlanState) -> PlanState:
        run = run_context(state)
        await self.rt.audit.write("step.started", run, PLANNER, {"step": "gather"})
        records = await read_household(self.planner, run, state["household_id"])
        brief = PlannerBrief(
            household_id=state["household_id"],
            household_name=records.profile.name,
            as_of_date=self.rt.settings.as_of_date,
            accounts=records.accounts,
            cash_flow=records.cash_flow,
            profile=records.profile,
            score=records.score,
            evidence=records.evidence,
        )
        plan = await self._plan(state)
        await self._save(
            plan.model_copy(
                update={
                    "household_name": records.profile.name,
                    "balance_sheet": balance_sheet(records),
                    "score": records.score,
                }
            )
        )
        return {"brief": brief.model_dump(mode="json")}

    # ---- 2. plan -----------------------------------------------------------

    async def plan(self, state: PlanState) -> PlanState:
        run, provider = run_context(state), state["provider"]
        await self.rt.audit.write("step.started", run, PLANNER, {"step": "plan"})
        tools = PlannerTools(self.rt, run, await self._plan(state))
        # The planner's tool set is fixed, because its workflow is fixed. The
        # definitions are generated from the catalogue, without the household:
        # the executor takes that from the run.
        model = get_chat_model("planner", provider).bind_tools(self.rt.tools.scopes.model_tools(PLANNER))
        # The prompt's list of tools is built from the same specs the model is bound to.
        messages = planner_messages(
            PlannerBrief.model_validate(state["brief"]),
            self.rt.settings.bank_name,
            MAX_PLANNER_TURNS,
            self.rt.tools.scopes.model_specs(PLANNER),
        )

        for turn in range(1, MAX_PLANNER_TURNS + 1):
            reply = await self.rt.invoke_model(
                model, messages, run=run, actor=PLANNER, role="planner", provider=provider, turn=turn
            )
            messages.append(reply)
            if not reply.tool_calls:
                messages.append(HumanMessage(NUDGE))
                continue
            # Several calls in one turn run in order, with one tool message each.
            for call in reply.tool_calls:
                content, ok = await tools.call(call["name"], dict(call["args"]))
                messages.append(
                    ToolMessage(
                        content, tool_call_id=call["id"] or "", name=call["name"], status="success" if ok else "error"
                    )
                )
            if tools.finished:
                break
        else:
            raise PlanRunError(f"The planner did not finish within {MAX_PLANNER_TURNS} model turns.")

        plan = tools.plan
        invest = next((r for r in plan.recommendations if r.kind == "invest_cash"), None)
        if invest is not None:
            # The chart on the review screen is for the accepted amount, never a refused one.
            plan.projection = tools.projection_for(invest.amount, invest.portfolio_id) or await self._project(
                run, invest
            )
        # Nothing the planner wrote has been checked yet, so its sentences do not
        # go into the plan store, where a screen could read them. They go to the
        # check step in the graph state. The store gets the titles, amounts and
        # rule results, which were built in code from what the policy checked.
        await self._save(without_statements(plan))
        return {
            "unattached_refusals": [d.model_dump(mode="json") for d in tools.pending_denials],
            "unchecked_plan": plan.model_dump(mode="json"),
        }

    # ---- 3. check ----------------------------------------------------------

    async def check(self, state: PlanState) -> PlanState:
        """Check every sentence before any screen can show it. This step fails closed.

        1. Code: a statement must cite a record, and the run must have read it.
        2. Code: a dollar figure in a statement must be in the records it cites.
        3. The checker model reads what is left. It did not write the plan.
        A statement the checker refuses is dropped. A statement the checker gives
        no verdict on is not confirmed, and is dropped too. A plan with anything
        dropped does not pass, and the route step sends it to full review.
        """
        run, provider = run_context(state), state["provider"]
        await self.rt.audit.write("step.started", run, CHECKER, {"step": "check"})
        unchecked = state.get("unchecked_plan")
        if not unchecked:
            raise PlanRunError("The planner's sentences did not reach the check step, so the plan cannot be checked.")
        plan = Plan.model_validate(unchecked)
        total = len(plan_statements(plan))
        registry = await self.rt.stores.evidence.all(run.run_id)

        # The code checks run for every model provider, before any model is asked.
        plan, by_refs = check_plan(plan, set(registry))
        plan, by_figures = check_figures(plan, registry)

        # Then a second model, which did not write the plan, reads what is left.
        remaining = plan_statements(plan)
        by_checker: list = []
        unconfirmed: list = []
        if remaining:
            checker = structured_model("checker", provider, CheckerReport)
            reply = await self.rt.invoke_model(
                checker,
                checker_messages(remaining, registry),
                run=run,
                actor=CHECKER,
                role="checker",
                provider=provider,
            )
            report = reply.get("parsed")
            if not isinstance(report, CheckerReport):
                raise PlanRunError("The checker did not return a verdict that could be read.")
            plan, by_checker, unconfirmed = apply_checker_verdicts(plan, report.verdicts)

        # A statement the checker was silent on is removed by code, so the row says so.
        for actor, dropped in ((POLICY, by_refs + by_figures), (CHECKER, by_checker), (POLICY, unconfirmed)):
            for item in dropped:
                await self.rt.audit.write(
                    "statement.dropped",
                    run,
                    actor,
                    {
                        "reason": item.reason,
                        "text": item.statement.text,
                        "statement_id": item.statement.statement_id,
                        "section": item.statement.section,
                    },
                )
        verdict = checker_verdict(total, by_refs, by_figures, by_checker, unconfirmed)
        await self._save(plan.model_copy(update={"checker": verdict}))
        await self.rt.audit.write("checker.verdict", run, CHECKER, verdict.model_dump(mode="json"))
        return {"unchecked_plan": None}

    # ---- 4. route ----------------------------------------------------------

    async def route(self, state: PlanState) -> PlanState:
        run = run_context(state)
        await self.rt.audit.write("step.started", run, POLICY, {"step": "route"})
        plan = await self._plan(state)
        # Two questions the policy answers from the customer's records, whatever
        # the planner chose to propose: may any advice be given (R1), and may the
        # customer be contacted (R4)? The lane must not depend on the model's choices.
        household_id, ctx = state["household_id"], self.rt.tools.policy_context(run)
        advice = await decide(ProposeRecommendation(household_id=household_id, kind="schedule_review"), ctx)
        outreach = await decide(CreateMeetingInvite(household_id=household_id), ctx)
        vulnerable = await customer_is_vulnerable(household_id, ctx)
        lane = lane_for(plan, state, advice, outreach, vulnerable=vulnerable)
        await self._save(
            plan.model_copy(update={"lane": lane.lane, "status": lane.status, "lane_reasons": lane.reasons})
        )
        await self.rt.audit.write(
            "plan.routed",
            run,
            POLICY,
            {
                "lane": lane.lane.value,
                "status": lane.status.value,
                "reasons": lane.reasons,
                "rulebook_version": advice.rulebook_version,
            },
        )
        return {}

    # ---- 5. draft ----------------------------------------------------------

    async def draft(self, state: PlanState) -> PlanState:
        run = run_context(state)
        await self.rt.audit.write("step.started", run, RELEASE, {"step": "draft"})
        plan = await self._plan(state)
        plan = await self._save(await self._create_drafts(run, plan, Profile.model_validate(state["brief"]["profile"])))
        await self.rt.stores.insights.link_plan(plan.household_id, plan.plan_id)

        # Everything a waiting plan needs is written here, because the next node
        # may do nothing before it stops.
        await self.rt.audit.write("step.started", run, RELEASE, {"step": "await_approval", "status": plan.status.value})
        await self.rt.audit.write(
            "approval.requested", run, RELEASE, {"lane": plan.lane.value, "status": plan.status.value}
        )
        info = await self.rt.stores.runs.get(run.run_id)
        if info is not None:
            await self.rt.stores.runs.save(info.model_copy(update={"status": "waiting_approval"}))
        return {}

    # ---- 6. await_approval -------------------------------------------------

    async def await_approval(self, state: PlanState) -> PlanState:
        # Nothing with a side effect may come before the interrupt: this node
        # runs again from its first line when the graph resumes.
        decision = interrupt({"plan_id": state["plan_id"], "waiting_for": "an advisor's decision"})
        return {"decision": decision}
