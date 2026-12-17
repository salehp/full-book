"""The two discovery tools: find_tools and describe_tool.

They answer one question for a model: "what else may I use?" The Ask agent is
bound to a small core set of tools, so that a long tool list does not crowd its
context. When a question needs something else, it searches here, and the tool
it finds is bound on its next turn.

What discovery can and cannot do:
- It lists only tools inside the caller's own scope, and only tools that read.
  A tool that writes is never listed, whoever asks.
- It grants nothing. Rule R6 checks the caller's scope on every call, whether
  or not the tool was found here. A model that names a tool outside its scope
  is refused exactly as before.
- Every call goes through the executor, so it is scope-checked and audited,
  and the audit row lists what was found.
- It is a text search over names and descriptions. There is no embedding and
  no model call.

The planner does not use discovery. Its workflow is fixed, so its tools are fixed.
"""

from __future__ import annotations

import re

from fullbook.domain.errors import ToolCallError
from fullbook.domain.gateway_types import ToolEnvelope

from .arguments import DescribeToolArgs, FindToolsArgs
from .catalogue import DISCOVERY_TOOLS
from .results import ToolDescription, ToolMatches, ToolSummary
from .scopes import ScopeTable
from .spec import ToolSpec

_STOP_WORDS = {
    "a", "an", "and", "are", "for", "from", "how", "of", "on", "or", "the", "this", "that", "to", "what", "which",
    "with", "is", "in", "it", "its", "their", "tool", "tools", "can", "do", "does", "household", "households",
}  # fmt: skip


def discoverable(scopes: ScopeTable, actor: str) -> list[ToolSpec]:
    """What discovery may show this caller: the read tools in its own scope, less the discovery tools."""
    return [spec for spec in scopes.specs(actor) if spec.effect == "read" and spec.name not in DISCOVERY_TOOLS]


def _words(text: str) -> list[str]:
    return [w for w in re.findall(r"[a-z0-9]+", text.lower()) if len(w) > 2 and w not in _STOP_WORDS]


def _score(spec: ToolSpec, words: list[str]) -> int:
    """How many of the query's words appear in the tool's name or description. A name match counts double."""
    name = spec.name.lower().replace("_", " ").replace(".", " ")
    text = f"{name} {spec.description.lower()}"
    score = 0
    for word in words:
        stem = word[:-1] if word.endswith("s") and len(word) > 3 else word
        if stem in name:
            score += 2
        elif stem in text:
            score += 1
    return score


def find_tools(scopes: ScopeTable, actor: str, arguments: FindToolsArgs) -> ToolEnvelope:
    words = _words(arguments.query)
    scored = [(spec, _score(spec, words)) for spec in discoverable(scopes, actor)]
    best = sorted(((spec, score) for spec, score in scored if score > 0), key=lambda item: (-item[1], item[0].name))
    found = [
        ToolSummary(name=spec.model_name, tool=spec.name, description=spec.description)
        for spec, _ in best[: arguments.limit]
    ]
    note = (
        "You can call these on your next turn."
        if found
        else "No tool you may use matches. Try other words, or answer with what you have."
    )
    return ToolEnvelope(data=ToolMatches(query=arguments.query, tools=found, note=note), evidence=[])


def describe_tool(scopes: ScopeTable, actor: str, arguments: DescribeToolArgs) -> ToolEnvelope:
    wanted = arguments.name.strip()
    spec = next((s for s in discoverable(scopes, actor) if wanted in (s.model_name, s.name)), None)
    if spec is None:
        # The same answer for a tool that does not exist and for one outside the
        # caller's scope, so this cannot be used to map what else is there.
        raise ToolCallError("catalogue", "describe_tool", f"There is no tool named {wanted} that you can use.")
    return ToolEnvelope(
        data=ToolDescription(
            name=spec.model_name,
            tool=spec.name,
            description=spec.description,
            arguments=spec.argument_schema(),
            returns="An object with `data` and `evidence`: the records, and one citable evidence item for each fact.",
            result=spec.result_schema(),
        ),
        evidence=[],
    )
