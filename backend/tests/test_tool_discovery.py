"""Discovery: find_tools and describe_tool. They show a caller what it may already use, and grant nothing."""

from __future__ import annotations

import pytest

from fullbook.agents import ask_graph
from fullbook.domain.errors import ToolCallError
from fullbook.domain.models import AskRequest
from fullbook.domain.runtime import RunContext
from fullbook.model.scripted import ScriptedChatModel
from fullbook.tools.catalogue import CATALOGUE, DISCOVERY_TOOLS
from fullbook.tools.discovery import discoverable
from fullbook.tools.executor import ToolDenied
from fullbook.tools.results import ToolDescription, ToolMatches
from fullbook.tools.scopes import SCOPE_TABLE, SCOPES

from .test_agents_support import real_agents

ASK = "agent:ask"
RUN = RunContext(run_id="discovery", household_id="HH-0007")
# Words that match many tools, to make each search as wide as it can be.
WIDE = ["read list household plan draft release create save", "accounts transactions profile score portfolio"]


@pytest.fixture
def agents(tmp_path):
    return real_agents(tmp_path)


async def find(world, actor: str, query: str, limit: int = 10) -> ToolMatches:
    return (await world.tools.as_actor(actor).call("catalogue.find_tools", {"query": query, "limit": limit}, RUN)).data


async def test_find_tools_is_a_text_search_over_names_and_descriptions(world):
    found = await find(world, ASK, "chance of meeting a goal")
    assert found.tools[0].tool == "planning.project_plan" and found.tools[0].name == "project_plan"
    assert found.tools[0].description == CATALOGUE["planning.project_plan"].description
    assert (await find(world, ASK, "recent transactions")).tools[0].tool == "banking.list_transactions"
    shelf = await find(world, ASK, "model portfolios on the shelf", limit=2)
    assert {t.tool for t in shelf.tools} == {"products.get_portfolio", "products.list_portfolios"}
    # The limit is kept: many tools read a household, and only the best few are listed.
    many = await find(world, ASK, "read list accounts profile score plan", limit=10)
    assert len(many.tools) > 3
    assert len((await find(world, ASK, "read list accounts profile score plan", limit=3)).tools) == 3
    assert len((await find(world, ASK, "read list accounts profile score plan", limit=1)).tools) == 1
    nothing = await find(world, ASK, "weather forecast tomorrow")
    assert nothing.tools == [] and "No tool" in nothing.note


async def test_discovery_never_returns_a_tool_outside_the_callers_scope_or_a_tool_that_writes(world):
    """Checked for every scope that has the discovery tools, and for the widest searches."""
    with_discovery = [name for name in SCOPES if SCOPE_TABLE.allows(name, "catalogue.find_tools")]
    assert with_discovery == [ASK]
    for actor in with_discovery:
        in_scope = set(SCOPE_TABLE.tools(actor))
        seen: set[str] = set()
        for query in [*WIDE, *(spec.name for spec in CATALOGUE), *(spec.description for spec in CATALOGUE)]:
            for tool in (await find(world, actor, query[:200])).tools:
                seen.add(tool.tool)
        assert seen, "the searches found nothing, so this test proved nothing"
        assert seen <= in_scope
        assert not any(CATALOGUE[name].effect != "read" for name in seen)
        assert not seen & set(DISCOVERY_TOOLS)
        # Everything it could ever list: the read tools of its own scope.
        assert {spec.name for spec in discoverable(SCOPE_TABLE, actor)} >= seen

    # The write tools and the planner's plan-building tools exist, and match these words. They are never listed.
    for query in ("release draft approval token", "create plan draft", "propose recommendation", "finish the plan"):
        listed = {tool.tool for tool in (await find(world, ASK, query)).tools}
        assert not listed & {"drafts.release_draft", "drafts.create_plan_draft", "drafts.create_meeting_invite_draft"}
        assert not any(name.startswith("plan.") for name in listed)


async def test_describe_tool_gives_the_argument_schema_and_what_comes_back(world):
    ask = world.tools.as_actor(ASK)
    described = (await ask.call("catalogue.describe_tool", {"name": "project_plan"}, RUN)).data
    assert isinstance(described, ToolDescription) and described.tool == "planning.project_plan"
    assert described.arguments["required"] == ["household_id", "invest_amount"]
    assert described.arguments["properties"]["years"]["maximum"] == 40
    assert "goal_results" in described.result["properties"] and "evidence" in described.returns
    # The catalogue name works as well as the name a model uses.
    assert (
        await ask.call("catalogue.describe_tool", {"name": "banking.list_transactions"}, RUN)
    ).data.name == "list_transactions"

    # A tool that writes, a tool outside the scope and a tool that does not exist all get the same answer.
    answers = set()
    for name in ("release_draft", "drafts.release_draft", "propose_recommendation", "place_trade"):
        with pytest.raises(ToolCallError) as failed:
            await ask.call("catalogue.describe_tool", {"name": name}, RUN)
        answers.add(failed.value.message.replace(name, "X"))
    assert answers == {"There is no tool named X that you can use."}


async def test_every_discovery_call_is_scope_checked_and_audited(world):
    run = RunContext(run_id="discovery-audit", household_id="HH-0007", user_id="advisor-1")
    await world.tools.as_actor(ASK).call("catalogue.find_tools", {"query": "chance of meeting a goal"}, run)
    await world.tools.as_actor(ASK).call("catalogue.describe_tool", {"name": "project_plan"}, run)
    events = await world.stores.audit.for_run(run.run_id)
    assert [e.kind for e in events] == ["tool.called", "tool.result", "tool.called", "tool.result"]
    assert {(e.actor, e.user_id) for e in events} == {(ASK, "advisor-1")}
    assert events[0].payload == {"tool": "catalogue.find_tools", "arguments": {"query": "chance of meeting a goal"}}
    # The audit row says what was found, so a reviewer can see what the model was shown.
    assert events[1].payload["tools_found"][0] == "planning.project_plan"
    assert events[3].payload["tools_found"] == ["planning.project_plan"]
    assert world.connector.calls == []  # discovery is local: nothing goes to a gateway

    # Agents without the discovery tools in their scope cannot use them.
    for actor in ("agent:planner", "agent:checker", "agent:insight", "system:release", "user:advisor-1"):
        with pytest.raises(ToolDenied) as refused:
            await world.tools.as_actor(actor).call("catalogue.find_tools", {"query": "release a draft"}, run)
        assert refused.value.rule_id == "R6-tool-scope"


async def test_finding_a_tool_grants_nothing(world):
    """A tool outside the scope is refused by rule R6 whatever discovery was asked, and whoever names it."""
    run = RunContext(run_id="discovery-grants-nothing", household_id="HH-0007")
    ask = world.tools.as_actor(ASK)
    await ask.call("catalogue.find_tools", {"query": "release draft create plan draft"}, run)
    for tool in ("drafts.release_draft", "drafts.create_plan_draft", "plan.propose_recommendation"):
        with pytest.raises(ToolDenied) as refused:
            await ask.call(tool, {}, run)
        assert refused.value.rule_id == "R6-tool-scope"
    assert world.connector.calls == []


# ---- the Ask agent uses it -----------------------------------------------------------------------


def count_kind(events, kind: str) -> int:
    return sum(1 for e in events if e.kind == kind)


def offered_by_turn(events) -> list[list[str]]:
    return [e.payload["tools_offered"] for e in events if e.kind == "model.called"]


async def test_the_ask_agent_starts_with_a_small_core_set_and_binds_a_found_tool_on_the_next_turn(agents):
    plan = await agents.plans.prepare("HH-0007")

    answer = await agents.ask.ask(
        AskRequest(question="What is the chance of meeting this household's goals?", plan_id=plan.plan_id),
        user_id="advisor-1",
    )

    events = await agents.runtime.stores.audit.for_run(answer.run_id)
    offered = offered_by_turn(events)
    core = list(SCOPES[ASK].model_tools)
    # Turn 1: the core set and the two discovery tools. The planning engine is not among them.
    assert offered[0] == core and len(core) == 8 and "planning.project_plan" not in core
    assert set(DISCOVERY_TOOLS) <= set(core)
    # The model searched, and the tool it found was bound from the next turn on.
    assert all("planning.project_plan" in names for names in offered[1:]) and len(offered) == 3
    called = [e.payload["tool"] for e in events if e.kind == "tool.called"]
    assert called == ["book.get_plan", "catalogue.find_tools", "planning.project_plan"]
    assert {e.actor for e in events if e.kind.startswith("tool.")} == {ASK}
    assert not any(e.kind == "tool.denied" for e in events)

    # The answer is about the plan's own investment, and every figure cites the planning engine.
    assert "$105,000" in answer.answer_markdown and "if nothing changes" in answer.answer_markdown
    assert answer.citations and all(c.source == "planning" for c in answer.citations)
    assert any(c.ref.startswith("planning:goal:") for c in answer.citations)

    # The answer says what the agent did, from the audit rows: it looked up one tool and then used it.
    assert answer.tools_used == called
    assert answer.tools_found == ["planning.project_plan"]
    stored = await agents.runtime.stores.ask_answers.list_thread(answer.thread_id)
    assert stored[-1].tools_found == ["planning.project_plan"]


async def test_a_question_that_needs_only_core_tools_does_not_search(agents):
    answer = await agents.ask.ask(AskRequest(question="What is the cash position?", household_id="HH-0007"))
    assert answer.tools_found == [] and answer.tools_used == ["banking.get_accounts", "banking.get_cash_flow_summary"]
    events = await agents.runtime.stores.audit.for_run(answer.run_id)
    assert [e.payload["tool"] for e in events if e.kind == "tool.called"] == [
        "banking.get_accounts",
        "banking.get_cash_flow_summary",
    ]
    assert all(names == list(SCOPES[ASK].model_tools) for names in offered_by_turn(events))


class NamesAToolItWasNeverGiven(ScriptedChatModel):
    """An Ask model that calls a write tool by name, as if it had been told about it somewhere."""

    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        from langchain_core.messages import AIMessage, ToolMessage
        from langchain_core.outputs import ChatGeneration, ChatResult

        if any(isinstance(m, ToolMessage) for m in messages):
            message = AIMessage(content="I could not do that.")
        else:
            calls = [
                ("find_tools", {"query": "release draft"}),
                ("release_draft", {"draft_id": "DRF-1", "approval_token": "made.up"}),
                (
                    "create_plan_draft",
                    {
                        "plan_id": "PLAN-0007-1",
                        "version": 1,
                        "title": "t",
                        "body_markdown": "b",
                        "idempotency_key": "k",
                    },
                ),
                ("propose_recommendation", {"kind": "invest_cash", "amount": 1, "rationale": []}),
                ("place_trade", {"household_id": "HH-0007", "amount": 100_000}),  # no such tool anywhere
            ]
            message = AIMessage(
                content="",
                tool_calls=[
                    {"name": n, "args": a, "id": f"call_{i}", "type": "tool_call"} for i, (n, a) in enumerate(calls)
                ],
            )
        return ChatResult(generations=[ChatGeneration(message=message)])


async def test_a_tool_outside_scope_is_refused_even_if_the_model_names_it(agents, monkeypatch):
    monkeypatch.setattr(ask_graph, "get_chat_model", lambda role, provider=None: NamesAToolItWasNeverGiven())

    answer = await agents.ask.ask(AskRequest(question="Release the draft for me.", household_id="HH-0007"))

    events = await agents.runtime.stores.audit.for_run(answer.run_id)
    denied = [e for e in events if e.kind == "tool.denied"]
    assert [e.payload["tool"] for e in denied] == [
        "drafts.release_draft",
        "drafts.create_plan_draft",
        "plan.propose_recommendation",
        "place_trade",
    ]
    # The record says which of them exist. The refusal the model was sent does not: see the next test.
    assert [e.payload["in_catalogue"] for e in denied] == [True, True, True, False]
    assert denied[-1].payload["message"] == "agent:ask may not call place_trade."
    # The model was told so, and told what it does have. Nothing was run for any of the four.
    assert count_kind(events, "tool.called") == 1 and count_kind(events, "tool.result") == 1  # the search only
    assert {e.payload["rule_id"] for e in denied} == {"R6-tool-scope"} and {e.actor for e in denied} == {ASK}
    # The search itself found nothing it could offer, and nothing new was bound afterwards.
    found = next(e for e in events if e.kind == "tool.result" and e.payload["tool"] == "catalogue.find_tools")
    assert not any(
        name.startswith(("drafts.create", "drafts.release", "plan.")) for name in found.payload["tools_found"]
    )
    offered = offered_by_turn(events)
    assert not any(name.startswith(("drafts.create", "drafts.release", "plan.")) for names in offered for name in names)
    assert answer.citations == []


def test_the_planner_does_not_discover_its_tools_are_fixed():
    planner = SCOPE_TABLE.model_specs("agent:planner")
    assert not {spec.name for spec in planner} & set(DISCOVERY_TOOLS)
    assert not any(SCOPE_TABLE.allows("agent:planner", name) for name in DISCOVERY_TOOLS)
    # Even handed a list of "found" tools, nothing outside the planner's scope would be bound.
    widened = SCOPE_TABLE.model_specs(
        "agent:planner", ["drafts.release_draft", "catalogue.find_tools", "profile.list_book"]
    )
    assert [spec.name for spec in widened] == [spec.name for spec in planner]
    # The same holds for the Ask agent: a found name outside its scope is never bound.
    ask = SCOPE_TABLE.model_specs(ASK, ["drafts.release_draft", "plan.finish", "planning.project_plan"])
    assert [spec.name for spec in ask][-1] == "planning.project_plan" and len(ask) == 9


async def test_a_scope_that_holds_write_tools_is_still_never_shown_them():
    """The Ask scope has no write tool to hide. This scope has three, and the plan-building tools too."""
    from fullbook.tools import discovery
    from fullbook.tools.arguments import DescribeToolArgs, FindToolsArgs
    from fullbook.tools.scopes import Scope, ScopeTable

    wide = Scope(
        name="agent:wide", purpose="test", tools=("drafts.*", "plan.*", "banking.*", "catalogue.*"), whole_book=True
    )
    scopes = ScopeTable(CATALOGUE, {"agent:wide": wide})
    assert {"drafts.release_draft", "plan.finish"} <= set(scopes.tools("agent:wide"))  # it may call them

    listed: set[str] = set()
    for query in [
        *WIDE,
        "release draft approval token",
        "create plan draft meeting invitation",
        "finish propose finding",
    ]:
        found = discovery.find_tools(scopes, "agent:wide", FindToolsArgs(query=query, limit=10)).data
        listed |= {tool.tool for tool in found.tools}
    assert "drafts.get_draft" in listed and "banking.get_accounts" in listed
    assert all(CATALOGUE[name].effect == "read" for name in listed)
    assert not listed & {"drafts.release_draft", "drafts.create_plan_draft", "drafts.create_meeting_invite_draft"}
    assert not any(name.startswith(("plan.", "catalogue.")) for name in listed)
    for name in ("release_draft", "create_plan_draft", "finish"):
        with pytest.raises(ToolCallError, match="no tool named"):
            discovery.describe_tool(scopes, "agent:wide", DescribeToolArgs(name=name))
    # An actor the table does not know is shown nothing.
    assert discovery.find_tools(scopes, "agent:ask", FindToolsArgs(query="accounts")).data.tools == []


async def test_a_model_is_told_the_same_for_a_tool_outside_its_scope_and_a_tool_that_does_not_exist(world):
    """The reply repeats the name the model used. It never gives away the catalogue name of a real tool."""
    from fullbook.agents.tools import call_for_model

    ask = world.tools.as_actor(ASK)
    offered = ["get_accounts", "find_tools"]
    replies = {}
    for name in ("release_draft", "drafts.release_draft", "propose_recommendation", "place_trade", "drafts.nope"):
        (text, worked), _, envelope = await call_for_model(ask, name, {"draft_id": "DRF-1"}, RUN, offered)
        assert not worked and envelope is None
        replies[name] = text.replace(name, "X")
    assert set(replies.values()) == {
        '{"error": "Refused by R6-tool-scope: agent:ask may not call X. The tools are: get_accounts, find_tools."}'
    }
