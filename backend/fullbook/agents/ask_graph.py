"""The Ask agent: answers an advisor's question with cited records. It can only read.

    model <-> tools, then answer

- model    the Ask model replies, usually with tool calls
- tools    each call runs as `agent:ask`, whose scope has no write tool
- answer   citations the run never read are removed in code, then the answer is stored

The model is not bound to every tool in its scope. It gets a small core set and
two discovery tools, `find_tools` and `describe_tool`. A tool it finds is bound
on its next turn. Discovery only changes what the model is shown. What it may
call is decided by its scope on every call (rule R6), found or not.

The model cites a record by its ref in square brackets. Code turns those into
[1], [2] and builds the citation list from the run's evidence registry, so an
answer can never show a source that was not read.
"""

from __future__ import annotations

import logging
import uuid
from typing import Annotated, TypedDict

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.message import add_messages

from fullbook.domain.models import AskAnswer, AskRequest, RunInfo
from fullbook.domain.runtime import RunContext
from fullbook.governance.evidence import number_citations
from fullbook.model.factory import SCRIPTED, get_chat_model
from fullbook.model.prompts import ask_messages, split_follow_ups, text_of
from fullbook.telemetry import span, traced_node
from fullbook.tools.executor import ToolDenied

from .book import BookReader, latest_plan
from .runtime import ModelCallDenied, Runtime, new_run_id, now
from .tools import ASK, AskTools

log = logging.getLogger(__name__)

MAX_ASK_TURNS = 6
HISTORY_ANSWERS = 4  # earlier answers of the same thread that the model is shown
FOLLOW_UPS = 3
ALWAYS_ANSWERABLE = "What can I ask about?"  # the last resort when a third follow-up is needed
OUT_OF_TURNS = "I could not finish looking that up in the turns allowed. Try a narrower question."


class AskError(Exception):
    """The question could not be answered. The message is plain English."""


def _add_found(have: list[str] | None, found: list[str]) -> list[str]:
    """Keep every tool found so far, once, in the order found."""
    return list(dict.fromkeys([*(have or []), *found]))


class AskState(TypedDict, total=False):
    run_id: str
    provider: str
    user_id: str | None  # the person who asked
    household_id: str | None
    messages: Annotated[list[BaseMessage], add_messages]
    turns: int
    discovered: Annotated[list[str], _add_found]  # catalogue names the model found through discovery


class _Nodes:
    def __init__(self, runtime: Runtime, book: BookReader) -> None:
        self.rt = runtime
        self.book = book

    def _context(self, state: AskState) -> RunContext:
        return RunContext(run_id=state["run_id"], household_id=state.get("household_id"), user_id=state.get("user_id"))

    def _offered(self, state: AskState) -> list:
        """The tools the model is bound to on this turn: the core set, then what it has found."""
        return self.rt.tools.scopes.model_specs(ASK, state.get("discovered") or [])

    async def model(self, state: AskState) -> AskState:
        turn = state.get("turns", 0) + 1
        offered = self._offered(state)
        # The definitions are generated from the catalogue. A found tool outside the scope is never bound.
        definitions = self.rt.tools.scopes.model_tools(ASK, state.get("discovered") or [])
        model = get_chat_model("ask", state["provider"]).bind_tools(definitions)
        reply = await self.rt.invoke_model(
            model,
            state["messages"],
            run=self._context(state),
            actor=ASK,
            role="ask",
            provider=state["provider"],
            turn=turn,
            tools_offered=[spec.name for spec in offered],
        )
        return {"messages": [reply], "turns": turn}

    async def tools(self, state: AskState) -> AskState:
        tools = AskTools(self.rt, self.book, self._context(state))
        offered = [spec.model_name for spec in self._offered(state)]
        results, discovered = [], []
        for call in state["messages"][-1].tool_calls:  # type: ignore[union-attr]
            (content, ok), found = await tools.call(call["name"], dict(call["args"]), offered)
            discovered += found
            results.append(
                ToolMessage(
                    content, tool_call_id=call["id"] or "", name=call["name"], status="success" if ok else "error"
                )
            )
        return {"messages": results, "discovered": discovered}


def _next_step(state: AskState) -> str:
    last = state["messages"][-1]
    wants_tools = isinstance(last, AIMessage) and bool(last.tool_calls)
    return "tools" if wants_tools and state.get("turns", 0) < MAX_ASK_TURNS else END


def build_ask_graph(runtime: Runtime, book: BookReader):
    nodes = _Nodes(runtime, book)
    graph = StateGraph(AskState)
    graph.add_node("model", traced_node("ask", "model", nodes.model))
    graph.add_node("tools", traced_node("ask", "tools", nodes.tools))
    graph.add_edge(START, "model")
    graph.add_conditional_edges("model", _next_step, ["tools", END])
    graph.add_edge("tools", "model")
    # No checkpointer: a question has no pause. A thread's history is its stored answers.
    return graph.compile()


class AskAgent:
    def __init__(self, runtime: Runtime, book: BookReader) -> None:
        self._rt = runtime
        self._book = book
        self.graph = build_ask_graph(runtime, book)

    async def ask(self, request: AskRequest, user_id: str | None = None) -> AskAnswer:
        """Answer one question. `household_id` and `plan_id` say what the advisor is looking at.

        `user_id` is the person who asked. Every audit row of the run names them.
        The agent still reads as `agent:ask`, with its own read-only scope.
        """
        stores = self._rt.stores
        provider = self._rt.provider()
        plan = await stores.plans.get(request.plan_id) if request.plan_id else None
        household_id = request.household_id or (plan.household_id if plan else None)
        thread_id = request.thread_id or f"THR-{uuid.uuid4().hex[:10].upper()}"

        history: list[BaseMessage] = []
        for earlier in (await stores.ask_answers.list_thread(thread_id))[-HISTORY_ANSWERS:]:
            history += [HumanMessage(f"Question: {earlier.question}"), AIMessage(earlier.answer_markdown)]

        run = RunInfo(
            run_id=new_run_id(),
            kind="ask",
            plan_id=plan.plan_id if plan else None,
            household_id=household_id,
            status="running",
            mode="scripted" if provider == SCRIPTED else "live",
            started_at=now(),
            started_by=user_id,
        )
        # Tool and model events carry no plan id, so they stay out of the plan's
        # own timeline. The one `ask.answered` line carries it.
        ctx = RunContext(run_id=run.run_id, household_id=household_id, user_id=user_id)
        await stores.runs.save(run)
        await self._rt.audit.write("run.started", ctx, ASK, {"kind": "ask", "mode": run.mode})
        await self._rt.audit.write("step.started", ctx, ASK, {"step": "answer"})
        try:
            with span("ask.run", ctx, {"fullbook.run.mode": run.mode}):
                state = await self.graph.ainvoke(
                    {
                        "run_id": run.run_id,
                        "provider": provider,
                        "user_id": user_id,
                        "household_id": household_id,
                        "messages": ask_messages(request.question, household_id, run.plan_id, history),
                    }
                )
        except Exception as exc:  # the run must end in a recorded state
            log.exception("ask run %s failed", run.run_id)
            # The budget (R10) or the kill switch (R11) ended the run. Say so in its own words.
            stopped_by_a_rule = isinstance(exc, (ToolDenied, ModelCallDenied))
            error = str(exc) if stopped_by_a_rule else f"{type(exc).__name__}: {exc}"
            await self._rt.audit.write("run.failed", ctx, ASK, {"error": error})
            await stores.runs.save(run.model_copy(update={"status": "failed", "finished_at": now()}))
            if stopped_by_a_rule:
                raise AskError(f"The question was stopped by a rule. {exc.message}") from exc
            raise AskError("The question could not be answered. The model or a gateway did not reply.") from exc

        last = state["messages"][-1]
        ran_out = isinstance(last, AIMessage) and bool(last.tool_calls)
        body, follow_ups = split_follow_ups(OUT_OF_TURNS if ran_out else text_of(last))
        # Code, not the model, decides which sources are shown: only records this run read.
        numbered = number_citations(body, await stores.evidence.all(run.run_id))
        # What the agent did, from the audit rows of this run. A refused call is not a call that was made.
        called = [e.payload.get("tool", "") for e in await stores.audit.for_run(run.run_id) if e.kind == "tool.called"]
        # What it found through discovery and was then given, beyond the tools it always has.
        core = {spec.name for spec in self._rt.tools.scopes.model_specs(ASK, [])}
        found = [name for name in dict.fromkeys(state.get("discovered") or []) if name not in core]
        answer = AskAnswer(
            answer_id=f"ANS-{uuid.uuid4().hex[:10].upper()}",
            thread_id=thread_id,
            run_id=run.run_id,
            question=request.question.strip(),
            answer_markdown=numbered.text,
            citations=numbered.citations,
            follow_ups=await self._three_follow_ups(request.question, follow_ups, household_id, run.plan_id, user_id),
            model=self._rt.model_info(provider),
            created_at=now(),
            tools_used=called,
            tools_found=found,
        )
        await stores.ask_answers.save(answer)
        await self._rt.audit.write(
            "ask.answered",
            ctx.model_copy(update={"plan_id": run.plan_id}),
            ASK,
            {
                "question": answer.question,
                "answer_id": answer.answer_id,
                "citations": len(answer.citations),
                "citations_removed": numbered.unknown_refs,
            },
        )
        await self._rt.audit.write("run.completed", ctx, ASK, {})
        await stores.runs.save(run.model_copy(update={"status": "completed", "finished_at": now()}))
        return answer

    async def _three_follow_ups(
        self,
        question: str,
        from_model: list[str],
        household_id: str | None,
        plan_id: str | None,
        user_id: str | None = None,
    ) -> list[str]:
        """The model's follow-ups, topped up from the starter questions to exactly three."""
        asked = question.strip().lower()
        chosen: list[str] = []
        for candidate in [*from_model, *await self.suggestions(household_id, plan_id, user_id), ALWAYS_ANSWERABLE]:
            if len(chosen) < FOLLOW_UPS and candidate.lower() != asked and candidate not in chosen:
                chosen.append(candidate)
        return chosen

    async def suggestions(
        self, household_id: str | None = None, plan_id: str | None = None, user_id: str | None = None
    ) -> list[str]:
        """Starter questions for what the advisor is looking at.

        The scripted model has prepared answers only, so it is offered only the
        questions it can answer. A real model is also offered open ones. The
        records read to build them are read for `user_id`, the person looking.
        """
        stores = self._rt.stores
        live = self._rt.provider() != SCRIPTED
        plan = await stores.plans.get(plan_id) if plan_id else None
        household_id = household_id or (plan.household_id if plan else None)

        if household_id is None:
            questions = [
                "Which households with no advisor hold the most elsewhere?",
                "Which deposits mature in the next 60 days?",
            ]
            queue = await self._book.queue(user_id=user_id)
            if queue:  # the household at the top of the morning queue
                questions += [
                    f"Why is {queue[0].household_id} in the queue?",
                    f"What did the policy refuse for {queue[0].household_id}?",
                ]
            if live:
                questions += [
                    "Which plans in the queue need a full review, and why?",
                    "Which households have a customer record that is out of date?",
                ]
            return questions

        plan = plan or await latest_plan(stores, household_id)
        questions = []
        if plan and any(r.denied_attempts for r in plan.recommendations):
            questions.append("Why was the first proposal refused?")
        elif plan:
            questions.append("What did the policy refuse on this plan?")
        if live:
            commitments = (await self._book.profile(household_id, user_id=user_id)).commitments
            if commitments:
                label = commitments[0].label
                questions.append(f"What would change if the {label[:1].lower()}{label[1:]} were not due?")
        questions.append("Why is this household in the queue?" if plan else "Why does this household have its score?")
        questions += [
            # Needs the planning engine, which is not in the Ask agent's core set. The agent finds it through discovery.
            "What is the chance of meeting this household's goals?",
            "What is this household's cash position?",
            "How much does this household hold outside the bank?",
            "What is maturing for this household?",
        ]
        return questions[:6]
