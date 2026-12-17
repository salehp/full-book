"""The Ask agent: cited answers, read-only tools, and starter questions."""

from __future__ import annotations

import re

import pytest
from langchain_core.messages import AIMessage
from langchain_core.outputs import ChatGeneration, ChatResult

from fullbook.agents import ask_graph
from fullbook.domain.models import AskRequest
from fullbook.domain.runtime import RunContext
from fullbook.model.scripted import ScriptedChatModel
from fullbook.tools.catalogue import CATALOGUE
from fullbook.tools.executor import ToolDenied

from .test_agents_support import real_agents


@pytest.fixture
def agents(tmp_path):
    return real_agents(tmp_path)


def markers(text: str) -> list[int]:
    return sorted({int(n) for n in re.findall(r"\[(\d+)\]", text)})


async def test_it_explains_the_refusal_on_the_plan_the_advisor_is_looking_at(agents):
    stores = agents.runtime.stores
    plan = await agents.plans.prepare("HH-0007")

    answer = await agents.ask.ask(AskRequest(question="Why was the first proposal refused?", plan_id=plan.plan_id))

    assert "R3-cash-floor" in answer.answer_markdown and "$107,200" in answer.answer_markdown
    # Citations are numbered in order, and every number has its record.
    assert answer.citations and markers(answer.answer_markdown) == list(range(1, len(answer.citations) + 1))
    assert "banking:totals:HH-0007:liquid_cash" in {e.ref for e in answer.citations}
    assert not re.search(r"\[[a-z_]+:", answer.answer_markdown)  # no raw refs are left in the text
    assert len(answer.follow_ups) == 3 and answer.question not in answer.follow_ups
    assert answer.model.scripted

    run = await stores.runs.get(answer.run_id)
    assert (run.kind, run.status, run.household_id, run.plan_id) == ("ask", "completed", "HH-0007", plan.plan_id)
    events = await stores.audit.for_run(answer.run_id)
    assert [e.kind for e in events][:2] == ["run.started", "step.started"]
    assert events[-2].kind == "ask.answered" and events[-1].kind == "run.completed"
    # The plan's own timeline gets one line for the question, and none of the tool calls.
    on_plan = [e for e in await stores.audit.for_plan(plan.plan_id) if e.run_id == answer.run_id]
    assert [e.kind for e in on_plan] == ["ask.answered"]
    assert await stores.ask_answers.get(answer.answer_id) == answer


class CitesWhatItNeverRead(ScriptedChatModel):
    def _generate(self, messages, stop=None, run_manager=None, **kwargs):
        text = (
            "Liquid cash is $214,000 [banking:totals:HH-0007:liquid_cash]. "
            "The household also holds $5,000,000 in gold [banking:account:ACC-99999]."
        )
        return ChatResult(generations=[ChatGeneration(message=AIMessage(content=text))])


async def test_a_citation_the_run_never_read_is_removed_in_code(agents, monkeypatch):
    # This model answers from memory. It calls no tool, so the run has read nothing.
    monkeypatch.setattr(ask_graph, "get_chat_model", lambda role, provider=None: CitesWhatItNeverRead())

    answer = await agents.ask.ask(AskRequest(question="What is the cash position?", household_id="HH-0007"))

    assert answer.citations == [] and markers(answer.answer_markdown) == []
    assert "[banking:" not in answer.answer_markdown
    answered = [e for e in await agents.runtime.stores.audit.for_run(answer.run_id) if e.kind == "ask.answered"]
    assert answered[0].payload["citations_removed"] == [
        "banking:totals:HH-0007:liquid_cash",
        "banking:account:ACC-99999",
    ]
    assert len(answer.follow_ups) == 3


async def test_it_only_reads(agents):
    await agents.plans.prepare("HH-0007")
    questions = [
        ("What is this household's cash position?", "HH-0007"),
        ("Why is this household in the queue?", "HH-0007"),
        ("How much does this household hold outside the bank?", "HH-0007"),
        ("What is maturing for this household?", "HH-0007"),
        ("Why was the first proposal refused?", "HH-0007"),
    ]
    called: set[str] = set()
    for question, household_id in questions:
        answer = await agents.ask.ask(AskRequest(question=question, household_id=household_id))
        assert answer.citations, question
        events = await agents.runtime.stores.audit.for_run(answer.run_id)
        assert {e.actor for e in events if e.kind == "tool.called"} <= {"agent:ask"}
        called |= {e.payload["tool"] for e in events if e.kind == "tool.called"}

    assert called and not any(CATALOGUE[tool].writes for tool in called)
    # Its scope has no write tool, so it could not write even if the model asked.
    run = RunContext(run_id="test-ask-scope", household_id="HH-0007")
    for tool in ("drafts.create_plan_draft", "drafts.release_draft", "drafts.create_meeting_invite_draft"):
        with pytest.raises(ToolDenied) as refused:
            await agents.runtime.tools.as_actor("agent:ask").call(tool, {}, run)
        assert refused.value.rule_id == "R6-tool-scope"


async def test_it_answers_about_a_covered_household_that_is_not_in_the_queue(agents):
    answer = await agents.ask.ask(AskRequest(question="What is the cash position?", household_id="HH-0055"))

    assert "$96,000" in answer.answer_markdown
    assert answer.citations[0].ref == "banking:totals:HH-0055:liquid_cash"


async def test_it_answers_about_the_whole_book_from_the_insight_cards(agents):
    await agents.insights.scan()

    answer = await agents.ask.ask(AskRequest(question="Which households with no advisor hold the most elsewhere?"))

    assert "held elsewhere" in answer.answer_markdown and answer.citations
    assert len(answer.follow_ups) == 3


async def test_a_thread_keeps_its_answers_in_order(agents):
    first = await agents.ask.ask(AskRequest(question="What is the cash position?", household_id="HH-0007"))
    second = await agents.ask.ask(
        AskRequest(question="What is maturing for this household?", household_id="HH-0007", thread_id=first.thread_id)
    )

    assert second.thread_id == first.thread_id and "2027-01-20" in second.answer_markdown
    thread = await agents.runtime.stores.ask_answers.list_thread(first.thread_id)
    assert [a.answer_id for a in thread] == [first.answer_id, second.answer_id]


async def test_starter_questions_fit_what_the_advisor_is_looking_at(agents):
    plan = await agents.plans.prepare("HH-0007")

    for_book = await agents.ask.suggestions()
    for_plan = await agents.ask.suggestions(plan_id=plan.plan_id)
    for_household = await agents.ask.suggestions(household_id="HH-0055")

    assert for_book[:2] == [
        "Which households with no advisor hold the most elsewhere?",
        "Which deposits mature in the next 60 days?",
    ]
    assert "Why is HH-0007 in the queue?" in for_book
    assert for_plan[0] == "Why was the first proposal refused?"
    assert "Why is this household in the queue?" in for_plan
    assert for_household[0] == "Why does this household have its score?"
    # With the scripted model, every starter question is one it can answer with a cited record.
    for question in for_plan:
        answer = await agents.ask.ask(AskRequest(question=question, plan_id=plan.plan_id))
        assert answer.citations, question


async def test_a_real_model_is_also_offered_open_questions(agents, monkeypatch):
    from fullbook.config import get_settings

    monkeypatch.setenv("MODEL_PROVIDER", "anthropic")
    monkeypatch.setenv("ANTHROPIC_API_KEY", "test-key-not-real")
    get_settings.cache_clear()

    questions = await agents.ask.suggestions(household_id="HH-0007")

    assert "What would change if the university tuition for Tobi were not due?" in questions
    assert any("full review" in q for q in await agents.ask.suggestions())


async def test_a_question_that_uses_up_its_model_calls_ends_as_a_recorded_failure(agents, monkeypatch):
    from fullbook.agents.ask_graph import AskError
    from fullbook.config import get_settings

    monkeypatch.setenv("RUN_MAX_MODEL_CALLS", "1")
    get_settings.cache_clear()
    with pytest.raises(AskError, match=r"stopped by a rule.*budget of 1 model calls"):
        # Needs three model turns: read the plan and search, run the projection, answer.
        await agents.ask.ask(
            AskRequest(question="What is the chance of meeting this household's goals?", household_id="HH-0007")
        )

    stores = agents.runtime.stores
    (run,) = await stores.runs.list_runs(kind="ask")
    assert run.status == "failed"
    events = await stores.audit.for_run(run.run_id)
    assert sum(1 for e in events if e.kind == "model.called") == 1
    (denied,) = [e for e in events if e.kind == "model.denied"]
    assert denied.payload["rule_id"] == "R10-run-budget" and denied.actor == "agent:ask"
    assert events[-1].kind == "run.failed" and "R10-run-budget" in events[-1].payload["error"]
