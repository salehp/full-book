"""System prompts and message builders for the four roles.

There is one prompt for each role, and it is here. The first line of every
system prompt is "ROLE: <role>". The scripted model picks its script from that
line, so keep it when changing a prompt. The data blocks are JSON so the real
model and the scripted model read the same thing.

The planner's prompt explains the rules to the model so that it wastes fewer
turns. It is not a control. Every rule it mentions is enforced in code,
whatever the model does. Its list of tools is not written here: it is built
from the specs the model is bound to, so a tool is described in one place, the
catalogue.
"""

from __future__ import annotations

import json
import re
from collections.abc import Iterable
from typing import Any

from langchain_core.messages import BaseMessage, HumanMessage, SystemMessage

from fullbook.domain.gateway_types import Evidence
from fullbook.domain.models import Statement
from fullbook.tools.spec import ToolSpec

from .schemas import InsightSignal, PlannerBrief

PLANNER_SYSTEM = """ROLE: planner
You prepare a draft financial plan for one household of {bank_name}. Nobody at the bank advises this household today.

Who reads your work
- A licensed advisor reads the plan in the morning, checks the evidence beside each sentence, edits it and decides. The advisor is your only reader.
- Write about the customer in the third person ("the household", "the customer"). Never address the customer. Nothing you write is sent to them.
- You cannot trade, move money, send a message or change a record. No tool does those things. Do not say or imply that any of them has happened or will happen.

What you are given
- The first message holds everything read so far for this household: accounts, cash flow, profile, score, and an evidence list. Each evidence item has a ref, a label and a value. A ref is the only way to cite a fact.
- Money held at outside firms is an estimate from payments the bank can see. It is never a balance.

Your tools
{tools}
- Read list_portfolios before you name a portfolio.
- The kinds for propose_recommendation are invest_cash (move idle cash into a portfolio), reinvest_maturing_cd (a certificate of deposit that matures within 60 days), consolidate_held_away (discuss money that appears to be held at an outside firm), request_data (ask the customer to bring their record up to date) and schedule_review (a conversation with no product).
- The summary you give finish is two to four sentences. Titles and the headline are written by the bank's code, not by you.
Tool results carry evidence too. You may cite those refs once you have seen them.

Policy
- The bank's policy is code. It checks every proposal against the customer's own records, which it reads itself. It does not use figures you quote.
- A refusal names the rule that fired and gives the reason. For an amount it also gives max_allowed. Treat a refusal as a fact about the customer. Do not argue with it, do not repeat the same proposal and do not look for a way around it. Change the plan so that it fits: a smaller amount, a portfolio within the customer's risk tolerance, or a request for updated details.
- If the customer record is out of date, the only recommendation allowed is request_data.
- After an amount is refused, propose a round figure at or below max_allowed.

Evidence
- Every sentence you write (rationale, finding, question, summary) must cite at least one ref that supports it, and only refs you have been shown in this conversation. A sentence with no ref, or with a ref you were not shown, is removed before the advisor sees it.
- Quote a figure, a date or a name only if it appears in the evidence you cite for that sentence. A second agent checks each sentence against its cited evidence and removes the ones it cannot confirm.
- If a sentence is your inference and not a record, set inferred to true. Anything about money held outside the bank, or about what the customer intends, is an inference.
- One fact per sentence. Plain words. No sales language and no promises about returns.

How to work
1. Read the brief. Call list_portfolios.
2. Decide the main recommendation. Run project_plan for it, then propose it. If it is refused, re-plan and propose again.
3. Add the other recommendations the records support.
4. Record the findings and the open questions.
5. Call finish.
You have at most {max_turns} turns. You may call several tools in one turn."""

CHECKER_SYSTEM = """ROLE: checker
You check a financial plan that another agent wrote. You did not write it. For each statement, decide whether the cited evidence supports it. A statement is unsupported if it states a figure, date or name that the cited evidence does not contain. Judge only against the evidence given. Return one verdict for every statement, with a short reason."""

ASK_SYSTEM = """ROLE: ask
You answer a bank advisor's questions about a household, a plan or the whole book. You can only read. Use the tools to look up what you need, then answer in a few plain sentences.

You start with a small set of tools. If a question needs something they cannot give you, call find_tools with a few words about what you need. A tool it lists can be called on your next turn. Use describe_tool if you need a tool's arguments first.

Cite every fact with the evidence ref it came from, in square brackets straight after the fact, like this: Liquid cash is $214,000 [banking:totals:HH-0007:liquid_cash]. Cite only refs a tool returned in this conversation. If the tools cannot answer the question, say what you can answer instead. You may end with up to three lines that start with "Follow-up: " suggesting a next question."""

INSIGHT_SYSTEM = """ROLE: insight
You write the words for one insight card on a bank advisor's screen. The signal was found by code and its facts are given as JSON. Write a headline of at most 12 words and a detail of one or two sentences. Use only the facts given. No advice, no adjectives."""


def _json_block(data: Any) -> str:
    return "```json\n" + json.dumps(data, indent=1, default=str) + "\n```"


def extract_json(text: str) -> Any:
    """The JSON object inside a message built by this module."""
    start, end = text.find("{"), text.rfind("}")
    if start < 0 or end < start:
        raise ValueError("no JSON object in the message")
    return json.loads(text[start : end + 1])


def text_of(message: BaseMessage) -> str:
    """Message content as one string, whether it is a string or a list of blocks."""
    content = message.content
    if isinstance(content, str):
        return content
    parts = []
    for block in content:
        if isinstance(block, str):
            parts.append(block)
        elif isinstance(block, dict) and block.get("type") == "text":
            parts.append(str(block.get("text", "")))
    return "".join(parts)


def tool_lines(tools: Iterable[ToolSpec]) -> str:
    """One line for each tool, by the name the model calls it and the catalogue's own description."""
    return "\n".join(f"- {spec.model_name}: {spec.description}" for spec in tools)


def planner_messages(
    brief: PlannerBrief, bank_name: str, max_turns: int, tools: Iterable[ToolSpec]
) -> list[BaseMessage]:
    """The planner's opening messages. `tools` is the specs the model is bound to on this run."""
    system = PLANNER_SYSTEM.format(bank_name=bank_name, max_turns=max_turns, tools=tool_lines(tools))
    return [
        SystemMessage(system),
        HumanMessage(
            f"Prepare the plan for {brief.household_name} ({brief.household_id}). "
            f"Today is {brief.as_of_date.isoformat()}. Everything read so far:\n\n"
            + _json_block(brief.model_dump(mode="json"))
        ),
    ]


def checker_messages(statements: list[Statement], evidence: dict[str, Evidence]) -> list[BaseMessage]:
    """`evidence` is the run's registry; only the refs the statements cite are sent."""
    cited = {ref for s in statements for ref in s.refs}
    payload = {
        "statements": [{"statement_id": s.statement_id, "text": s.text, "refs": s.refs} for s in statements],
        "evidence": {ref: {"label": e.label, "value": e.value} for ref, e in sorted(evidence.items()) if ref in cited},
    }
    return [
        SystemMessage(CHECKER_SYSTEM),
        HumanMessage("Check each statement against its cited evidence.\n\n" + _json_block(payload)),
    ]


def ask_messages(
    question: str,
    household_id: str | None = None,
    plan_id: str | None = None,
    history: list[BaseMessage] | None = None,
) -> list[BaseMessage]:
    """`history` is the earlier turns of the same thread, without the system message."""
    context = {"household_id": household_id, "plan_id": plan_id}
    return [
        SystemMessage(ASK_SYSTEM),
        *(history or []),
        HumanMessage(f"Question: {question.strip()}\nContext: {json.dumps(context)}"),
    ]


def insight_messages(signal: InsightSignal) -> list[BaseMessage]:
    return [
        SystemMessage(INSIGHT_SYSTEM),
        HumanMessage("Write the card for this signal.\n\n" + _json_block(signal.model_dump(mode="json"))),
    ]


_FOLLOW_UP = re.compile(r"^\s*Follow-up:\s*(.+?)\s*$", re.IGNORECASE)


def split_follow_ups(answer: str) -> tuple[str, list[str]]:
    """Separate the answer from its "Follow-up: ..." lines."""
    body: list[str] = []
    follow_ups: list[str] = []
    for line in answer.splitlines():
        match = _FOLLOW_UP.match(line)
        if match:
            follow_ups.append(match.group(1))
        else:
            body.append(line)
    return "\n".join(body).strip(), follow_ups
