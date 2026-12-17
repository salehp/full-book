"""The tooling layer: every tool, and the one door every tool call goes through.

- spec.py        ToolSpec, the one definition of a tool
- arguments.py   the argument model of every tool
- results.py     result models of the local tools
- catalogue.py   CATALOGUE: every tool any model or code path can use
- scopes.py      which catalogue tools each caller may use, and what a model is bound to
- guards.py      the rules a tool declares, run before it
- executor.py    ToolExecutor: budget, scope, bind, validate, guards, audit, run, parse, evidence
- transport.py   how a call reaches an MCP server: long-lived clients, caller token, timeout, retry
- discovery.py   find_tools and describe_tool

README.md in this folder follows one tool call from the model to the audit log.
"""

from fullbook.domain.errors import ToolCallError

from .catalogue import CATALOGUE
from .executor import ActorTools, ToolDenied, ToolExecutor, controls_view
from .scopes import SCOPE_TABLE, SCOPES
from .spec import ToolSpec
from .transport import Connector, HttpConnector, InMemoryConnector

__all__ = [
    "CATALOGUE",
    "SCOPES",
    "SCOPE_TABLE",
    "ActorTools",
    "Connector",
    "HttpConnector",
    "InMemoryConnector",
    "ToolCallError",
    "ToolDenied",
    "ToolExecutor",
    "ToolSpec",
    "controls_view",
]
