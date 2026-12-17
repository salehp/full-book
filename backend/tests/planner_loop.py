"""A minimal planner loop, for tests.

The plan graph owns the real loop. This one exists to prove that the scripted
planner, the tool catalogue, the executor and the policy fit together, without
the rest of the graph: it gathers the brief, binds the planner's tools from the
catalogue, and runs model turns through the real `PlannerTools` until the model
stops calling tools.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from langchain_core.messages import BaseMessage, ToolMessage
from langgraph.checkpoint.memory import InMemorySaver

from fullbook.agents.records import read_household
from fullbook.agents.runtime import Runtime
from fullbook.agents.tools import PLANNER, PlannerTools
from fullbook.domain.models import Decision, PlanStatus
from fullbook.domain.runtime import RunContext
from fullbook.model.factory import get_chat_model
from fullbook.model.prompts import planner_messages
from fullbook.model.schemas import PlannerBrief
from fullbook.tools.results import ProposalResult

from .factories import make_plan

MAX_TURNS = 12


@dataclass
class PlannerRun:
    turns: int = 0
    tool_names: list[str] = field(default_factory=list)
    proposals: list[tuple[dict[str, Any], Decision]] = field(default_factory=list)
    findings: list[dict[str, Any]] = field(default_factory=list)
    questions: list[dict[str, Any]] = field(default_factory=list)
    finish: dict[str, Any] | None = None
    final_text: str = ""
    messages: list[BaseMessage] = field(default_factory=list)
    tools: PlannerTools | None = None

    def of_kind(self, kind: str) -> list[tuple[dict[str, Any], Decision]]:
        return [p for p in self.proposals if p[0]["kind"] == kind]

    def statements(self) -> list[dict[str, Any]]:
        out = list(self.findings) + list(self.questions) + list((self.finish or {}).get("summary", []))
        for args, _ in self.proposals:
            out.extend(args["rationale"])
        return out


def runtime_of(world) -> Runtime:
    return Runtime(stores=world.stores, tools=world.tools, audit=world.audit, saver=InMemorySaver())


async def gather_brief(world, run: RunContext) -> PlannerBrief:
    hh = run.household_id
    assert hh
    records = await read_household(world.tools.as_actor(PLANNER), run, hh)
    return PlannerBrief(
        household_id=hh,
        household_name=records.profile.name,
        as_of_date="2026-12-15",
        accounts=records.accounts,
        cash_flow=records.cash_flow,
        profile=records.profile,
        score=records.score,
        evidence=records.evidence,
    )


async def run_planner(world, run: RunContext) -> PlannerRun:
    """Run the scripted planner for the run's household, through the real tools and the real policy."""
    plan = make_plan(run.plan_id or "", run.household_id or "", run.run_id, status=PlanStatus.drafting, findings=[])
    tools = PlannerTools(runtime_of(world), run, plan)
    model = get_chat_model("planner").bind_tools(world.tools.scopes.model_tools(PLANNER))
    messages = planner_messages(
        await gather_brief(world, run), "Harbourline Bank", MAX_TURNS, world.tools.scopes.model_specs(PLANNER)
    )
    record = PlannerRun(messages=messages, tools=tools)
    for _ in range(MAX_TURNS):
        reply = await model.ainvoke(messages)
        messages.append(reply)
        record.turns += 1
        if not reply.tool_calls:
            record.final_text = str(reply.content)
            return record
        for call in reply.tool_calls:
            name, args = call["name"], call["args"]
            record.tool_names.append(name)
            content, ok = await tools.call(name, dict(args))
            # The script must fit the schema it is bound to: a call it makes is never an error.
            assert ok, f"{name} failed: {content}"
            if name == "propose_recommendation":
                result = ProposalResult.model_validate_json(content)
                record.proposals.append((args, Decision(allowed=result.accepted, results=result.results)))
            elif name == "add_finding":
                record.findings.append(args)
            elif name == "add_open_question":
                record.questions.append(args)
            elif name == "finish":
                record.finish = args
            messages.append(ToolMessage(content, tool_call_id=call["id"]))
    raise AssertionError(f"the planner did not finish within {MAX_TURNS} turns")
