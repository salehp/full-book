"""The agents' side of a tool call: what a model asked for, and the local code behind the local tools.

Every tool is defined once, in the catalogue (`fullbook.tools.catalogue`), and
every call goes through the executor (`fullbook.tools.executor`). This module
adds two things on top:

- `call_for_model` turns a model's tool call into an executor call and the
  executor's answer into the text of a tool message. A refusal or a failure is
  given back to the model as an error. It never stops the run, unless the
  budget or the kill switch refused: then the run ends.
- `PlannerTools` and `AskTools` hold the code for the local tools: the
  planner's plan-building tools, which work on the plan of one run, and the
  Ask agent's reads of the app's own stores.
"""

from __future__ import annotations

import json
from collections.abc import Iterable
from typing import Any

from pydantic import BaseModel

from fullbook.domain.errors import ToolCallError
from fullbook.domain.gateway_types import ToolEnvelope
from fullbook.domain.models import Plan, Recommendation, RuleResult, Statement
from fullbook.domain.runtime import RunContext
from fullbook.domain.text import plan_headline, recommendation_title
from fullbook.governance.policy import R6, ProposeRecommendation, decide
from fullbook.tools.arguments import (
    AddFindingArgs,
    AddOpenQuestionArgs,
    FinishArgs,
    GetPlanArgs,
    ListInsightsArgs,
    ListQueueArgs,
    ProposeRecommendationArgs,
    StatementInput,
)
from fullbook.tools.catalogue import CATALOGUE, DISCOVERY_TOOLS
from fullbook.tools.executor import ActorTools, ToolDenied
from fullbook.tools.results import ProposalResult, ToolAck
from fullbook.tools.scopes import ASK, PLANNER, POLICY
from fullbook.tools.spec import ToolSpec

from .book import BookReader, latest_plan
from .runtime import Runtime

__all__ = ["ASK", "PLANNER", "POLICY", "AskTools", "PlannerTools", "ToolReply", "call_for_model"]

ToolReply = tuple[str, bool]  # the JSON text for the tool message, and whether the call worked


def _ok(spec: ToolSpec, envelope: ToolEnvelope) -> ToolReply:
    shown: Any = envelope if spec.shows_model == "envelope" else envelope.data
    if isinstance(shown, BaseModel):
        shown = shown.model_dump(mode="json")
    return json.dumps(shown, default=str), True


def _error(message: str) -> ToolReply:
    return json.dumps({"error": message}), False


async def call_for_model(
    tools: ActorTools, name: str, args: dict[str, Any], run: RunContext, offered: Iterable[str]
) -> tuple[ToolReply, ToolSpec | None, ToolEnvelope | None]:
    """Run one tool call a model made. Returns the reply for the model, the spec and the result.

    `name` is the name the model used. `offered` is the list of model names the
    model was bound to, used only to word the reply to a scope refusal.
    The executor decides whether the call may run: a tool the model was not
    offered is still refused or allowed by the caller's scope, nothing else.

    A scope refusal (rule R6) reads the same for a tool outside the scope and
    for a tool that does not exist. It repeats the name as the model gave it and
    lists what the model was offered. The audit row holds which of the two it was.
    """
    spec = CATALOGUE.by_model_name(name)
    try:
        # A name that is not in the catalogue goes to the executor too. It refuses
        # the call (rule R6) and the refusal is in the audit log like any other.
        envelope = await tools.call(spec.name if spec else name, args, run)
    except ToolDenied as exc:
        if exc.stops_run:  # the budget is spent or tools are switched off: nothing the model does can help
            raise
        if exc.rule_id == R6:
            told = f"{tools.actor} may not call {name}. The tools are: {', '.join(offered)}."
            return _error(f"Refused by {exc.rule_id}: {told}"), spec, None
        return _error(f"Refused by {exc.rule_id}: {exc.message}"), spec, None
    except ToolCallError as exc:
        return _error(exc.message), spec, None
    assert spec is not None, "the executor runs nothing that is not in the catalogue"
    return _ok(spec, envelope), spec, envelope


class PlannerTools:
    """The planner's tools for one run. The plan is built up on `self.plan`."""

    def __init__(self, runtime: Runtime, run: RunContext, plan: Plan) -> None:
        self._runtime = runtime
        self._run = run
        self.plan = plan.model_copy(deep=True)
        self.finished = False
        # Refusals waiting for the accepted proposal that follows them.
        self.pending_denials: list[RuleResult] = []
        self._projections: dict[tuple[float, str | None], Any] = {}
        self._statements = 0
        # One policy context for the whole plan step, so the policy reads each record once in the step.
        self._policy = runtime.tools.policy_context(run)
        # The planner's handle on the executor, with the code for its plan-building tools.
        self.tools = runtime.tools.as_actor(
            PLANNER,
            local={
                "plan.propose_recommendation": self._propose,
                "plan.add_finding": self._add_finding,
                "plan.add_open_question": self._add_question,
                "plan.finish": self._finish,
            },
        )
        self.offered = [spec.model_name for spec in runtime.tools.scopes.model_specs(PLANNER)]

    async def call(self, name: str, args: dict[str, Any]) -> ToolReply:
        reply, spec, envelope = await call_for_model(self.tools, name, args, self._run, self.offered)
        if spec is not None and spec.name == "planning.project_plan" and envelope is not None:
            projection = envelope.data
            self._projections[(float(projection.inputs.invest_amount), projection.inputs.portfolio_id)] = projection
        return reply

    def projection_for(self, amount: float | None, portfolio_id: str | None) -> Any | None:
        """The projection the planner ran for exactly this amount and portfolio, if it ran one."""
        return self._projections.get((float(amount or 0), portfolio_id))

    # -- the plan-building tools --

    def _statement(self, item: StatementInput, section: str) -> Statement:
        self._statements += 1
        return Statement(
            statement_id=f"S-{self._statements:02d}",
            text=" ".join(item.text.split()),
            refs=list(dict.fromkeys(item.refs)),
            inferred=item.inferred,
            section=section,  # type: ignore[arg-type]
        )

    async def _propose(self, args: ProposeRecommendationArgs) -> ToolEnvelope:
        audit, run = self._runtime.audit, self._run
        # The model writes no title. The line in the audit log is built here
        # from the kind, the amount and the portfolio id it sent.
        proposal = {
            "kind": args.kind,
            "title": recommendation_title(args.kind, args.amount, args.portfolio_id),
            "amount": args.amount,
            "portfolio_id": args.portfolio_id,
        }
        await audit.write("recommendation.proposed", run, PLANNER, proposal)

        # The policy reads the customer's records itself. Nothing the model wrote is trusted.
        decision = await decide(
            ProposeRecommendation(
                household_id=run.household_id or "", kind=args.kind, amount=args.amount, portfolio_id=args.portfolio_id
            ),
            self._policy,
        )
        if not decision.allowed:
            denial = decision.denials[0]
            self.pending_denials.append(denial)
            await audit.write(
                "recommendation.denied",
                run,
                POLICY,
                {
                    "rule_id": denial.rule_id,
                    "message": denial.message,
                    "max_allowed": denial.max_allowed,
                    "rulebook_version": decision.rulebook_version,
                    "proposal": proposal,
                    "result": denial.model_dump(mode="json"),
                },
            )
            return ToolEnvelope(data=ProposalResult(accepted=False, results=decision.results))

        def fact(key: str) -> str | None:
            return next((r.facts[key] for r in decision.results if r.facts.get(key)), None)

        portfolio_name = fact("portfolio_name")
        recommendation = Recommendation(
            recommendation_id=f"REC-{len(self.plan.recommendations) + 1}",
            kind=args.kind,
            # The title is built in code for every kind, from the amount the
            # policy checked and the names it read from the records.
            title=recommendation_title(args.kind, args.amount, portfolio_name, fact("counterparty")),
            amount=args.amount,
            portfolio_id=args.portfolio_id,
            portfolio_name=portfolio_name,
            rationale=[self._statement(s, "rationale") for s in args.rationale],
            rule_results=decision.results,
            denied_attempts=self.pending_denials,
        )
        self.pending_denials = []
        self.plan.recommendations.append(recommendation)
        await audit.write(
            "recommendation.accepted",
            run,
            POLICY,
            {
                "title": recommendation.title,
                "recommendation_id": recommendation.recommendation_id,
                "rulebook_version": decision.rulebook_version,
                "results": [r.model_dump(mode="json") for r in decision.results],
            },
        )
        return ToolEnvelope(
            data=ProposalResult(
                accepted=True, recommendation_id=recommendation.recommendation_id, results=decision.results
            )
        )

    async def _add_finding(self, args: AddFindingArgs) -> ToolEnvelope:
        statement = self._statement(StatementInput(text=args.text, refs=args.refs, inferred=args.inferred), "finding")
        self.plan.findings.append(statement)
        await self._runtime.audit.write(
            "finding.added", self._run, PLANNER, {"text": statement.text, "statement_id": statement.statement_id}
        )
        return ToolEnvelope(data=ToolAck(statement_ids=[statement.statement_id]))

    async def _add_question(self, args: AddOpenQuestionArgs) -> ToolEnvelope:
        statement = self._statement(StatementInput(text=args.text, refs=args.refs), "question")
        self.plan.open_questions.append(statement)
        await self._runtime.audit.write(
            "question.added", self._run, PLANNER, {"text": statement.text, "statement_id": statement.statement_id}
        )
        return ToolEnvelope(data=ToolAck(statement_ids=[statement.statement_id]))

    async def _finish(self, args: FinishArgs) -> ToolEnvelope:
        # The headline is built in code from the accepted recommendations. The model writes none.
        self.plan.headline = plan_headline(self.plan.recommendations)
        self.plan.summary = [self._statement(s, "summary") for s in args.summary]
        self.finished = True
        return ToolEnvelope(data=ToolAck(statement_ids=[s.statement_id for s in self.plan.summary]))


class AskTools:
    """The Ask agent's tools for one question. All of them read."""

    def __init__(self, runtime: Runtime, book: BookReader, run: RunContext) -> None:
        self._runtime = runtime
        self._book = book
        self._run = run
        self.tools = runtime.tools.as_actor(
            ASK,
            local={
                "book.get_plan": self._get_plan,
                "book.list_queue": self._list_queue,
                "book.list_insights": self._list_insights,
            },
        )

    async def call(self, name: str, args: dict[str, Any], offered: Iterable[str]) -> tuple[ToolReply, list[str]]:
        """Run one call. Also returns the catalogue names of any tools the model found through discovery."""
        reply, spec, envelope = await call_for_model(self.tools, name, args, self._run, offered)
        found: list[str] = []
        if spec is not None and envelope is not None and spec.name in DISCOVERY_TOOLS:
            data = envelope.data
            found = [tool.tool for tool in data.tools] if hasattr(data, "tools") else [data.tool]
        return reply, found

    # -- reads of the app's own stores --

    async def _get_plan(self, args: GetPlanArgs) -> ToolEnvelope:
        stores = self._runtime.stores
        plan = None
        if args.plan_id:
            plan = await stores.plans.get(args.plan_id)
        elif args.household_id:
            plan = await latest_plan(stores, args.household_id)
        if plan is None:
            raise ToolCallError(
                "book", "get_plan", "No plan was found. Give a plan id, or the id of a household that has a plan."
            )
        # The plan's own evidence becomes citable in this answer. The executor records it for the run.
        evidence = list((await stores.evidence.all(plan.run_id)).values())
        return ToolEnvelope(data=plan, evidence=evidence)

    async def _list_insights(self, args: ListInsightsArgs) -> ToolEnvelope:
        insights = await self._runtime.stores.insights.list_insights(args.household_id)
        evidence = list({e.ref: e for i in insights for e in i.evidence}.values())
        return ToolEnvelope(data=insights, evidence=evidence)

    async def _list_queue(self, args: ListQueueArgs) -> ToolEnvelope:
        # The agent reads the book itself, for the person who asked.
        queue = await self._book.queue(user_id=self._run.user_id, actor=ASK)
        return ToolEnvelope(data=queue, evidence=[])
