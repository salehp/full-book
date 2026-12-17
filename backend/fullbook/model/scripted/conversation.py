"""Reading the conversation the scripted model is given, and building its reply."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage

from ..prompts import text_of


@dataclass
class Call:
    name: str
    args: dict[str, Any]
    result: Any  # parsed JSON of the tool message, or None
    failed: bool


def parse_json(content: str) -> Any:
    try:
        return json.loads(content)
    except ValueError:
        return None


def calls_in(messages: list[BaseMessage]) -> list[Call]:
    """Every tool call in the conversation, in order, paired with its result."""
    results: dict[str, ToolMessage] = {m.tool_call_id: m for m in messages if isinstance(m, ToolMessage)}
    calls: list[Call] = []
    for message in messages:
        if isinstance(message, AIMessage):
            for tool_call in message.tool_calls:
                reply = results.get(tool_call["id"] or "")
                parsed = parse_json(text_of(reply)) if reply is not None else None
                failed = reply is None or reply.status == "error" or parsed is None
                calls.append(Call(tool_call["name"], dict(tool_call["args"]), parsed, failed))
    return calls


def reply_with(messages: list[BaseMessage], tool_calls: list[tuple[str, dict[str, Any]]]) -> AIMessage:
    turn = sum(1 for m in messages if isinstance(m, AIMessage)) + 1
    return AIMessage(
        content="",
        tool_calls=[
            {"name": name, "args": args, "id": f"call_{turn}_{i}", "type": "tool_call"}
            for i, (name, args) in enumerate(tool_calls, start=1)
        ],
    )


def norm(text: str) -> str:
    return re.sub(r"[^a-z0-9]", "", text.lower())


def structured(messages: list[BaseMessage], tools: list[str], payload: dict[str, Any]) -> AIMessage:
    """Reply through the bound structured-output tool, or as JSON when none is bound."""
    if tools:
        return reply_with(messages, [(tools[0], payload)])
    return AIMessage(content=json.dumps(payload))


def last_human(messages: list[BaseMessage]) -> HumanMessage:
    return next(m for m in reversed(messages) if isinstance(m, HumanMessage))
