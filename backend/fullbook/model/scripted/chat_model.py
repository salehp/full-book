"""The LangChain chat model that follows a script. It reads the role and hands over to that role's script."""

from __future__ import annotations

import re
from typing import Any

from langchain_core.language_models.chat_models import BaseChatModel
from langchain_core.messages import BaseMessage, SystemMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from langchain_core.utils.function_calling import convert_to_openai_tool

from ..prompts import text_of
from .ask import Ask
from .checker import checker_reply
from .insight import insight_reply
from .planner import Planner

SCRIPTED_MODEL_NAME = "scripted-1"


def _role(messages: list[BaseMessage]) -> str:
    system = next((m for m in messages if isinstance(m, SystemMessage)), None)
    first_line = text_of(system).strip().splitlines()[0] if system and text_of(system).strip() else ""
    match = re.fullmatch(r"ROLE:\s*(planner|checker|ask|insight)", first_line.strip())
    if not match:
        raise ValueError(
            'the scripted model needs a system message whose first line is "ROLE: planner", '
            '"ROLE: checker", "ROLE: ask" or "ROLE: insight"'
        )
    return match.group(1)


class ScriptedChatModel(BaseChatModel):
    """A LangChain chat model that follows a script. See the module docstring."""

    @property
    def _llm_type(self) -> str:
        return "scripted"

    @property
    def _identifying_params(self) -> dict[str, Any]:
        return {"model": SCRIPTED_MODEL_NAME}

    def bind_tools(self, tools: Any, *, tool_choice: str | None = None, **kwargs: Any) -> Any:
        """Bind tools the same way a real model does. The script only calls tools that are bound."""
        return self.bind(tools=[convert_to_openai_tool(tool) for tool in tools])

    def _generate(
        self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any
    ) -> ChatResult:
        tools = [tool["function"]["name"] for tool in kwargs.get("tools") or []]
        role = _role(messages)
        if role == "planner":
            message = Planner(messages, tools).next()
        elif role == "checker":
            message = checker_reply(messages, tools)
        elif role == "insight":
            message = insight_reply(messages, tools)
        else:
            message = Ask(messages, tools).next()
        message.response_metadata = {"model_name": SCRIPTED_MODEL_NAME, "scripted": True}
        return ChatResult(generations=[ChatGeneration(message=message)])

    async def _agenerate(
        self, messages: list[BaseMessage], stop: Any = None, run_manager: Any = None, **kwargs: Any
    ) -> ChatResult:
        return self._generate(messages, stop=stop, **kwargs)
