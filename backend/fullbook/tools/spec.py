"""ToolSpec: the one definition of a tool.

Everything the app knows about a tool is on its spec: its name, where it runs,
what it may change, the shape of its arguments and of its result, which values
come from the run and not from the caller, the guards that must pass before it
runs, how long it may take and whether it is safe to try again.

The catalogue (catalogue.py) holds one spec for every tool. The schemas a model
is bound to, the scope check, the executor and the Controls screen all read the
same specs, so there is one tool surface, not several copies of it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Iterator
from dataclasses import dataclass
from functools import cache
from typing import Any, Literal

from pydantic import BaseModel, TypeAdapter, ValidationError

# What a tool may change.
#   read   returns records and changes nothing
#   run    changes only the working plan of the run it is called in; nothing
#          leaves the run until the check step and a person have passed it
#   write  changes a record outside the run (today: a draft in the drafts gateway)
Effect = Literal["read", "run", "write"]

# Values the executor takes from the run, not from the caller. For a caller
# that works on one household, they are filled in and may not be changed.
RunValue = Literal["household_id", "plan_id"]

DEFAULT_TIMEOUT_SECONDS = 10.0


@dataclass(frozen=True)
class ToolSpec:
    name: str  # "banking.get_accounts": the group, a dot, the tool
    description: str  # what the model and the Controls screen are told
    arguments: type[BaseModel]
    result: Any  # the type of the data the tool returns, for example AccountsData or list[Transaction]
    effect: Effect = "read"
    local: bool = False  # true: code inside the app. false: an MCP server named by the group.
    binds: tuple[RunValue, ...] = ()
    guards: tuple[str, ...] = ()  # names in guards.GUARDS, run in this order before the tool
    timeout_seconds: float = DEFAULT_TIMEOUT_SECONDS
    retry_safe: bool = False  # true only when calling it twice does no more than calling it once
    # What the model is sent back: the whole {data, evidence} envelope, or the data alone.
    shows_model: Literal["envelope", "data"] = "envelope"
    # Extra keys for the `tool.result` audit row, worked out from the typed data.
    audit_result: Callable[[Any], dict[str, Any]] | None = None
    # True when the arguments hold sentences a model wrote that no check has read
    # yet. The executor then marks the audit rows that carry the arguments.
    unchecked_text: bool = False

    def __post_init__(self) -> None:
        group, dot, tool = self.name.partition(".")
        if not (group and dot and tool) or "." in tool:
            raise ValueError(f"{self.name!r} is not a tool name. Use 'group.tool'.")
        if self.effect == "write" and not self.guards:
            # A tool that writes with nothing guarding it cannot be put in the catalogue.
            raise ValueError(f"{self.name} writes, so it must declare at least one guard.")
        if self.retry_safe and self.effect == "run":
            raise ValueError(f"{self.name} changes the run's plan, so it cannot be marked safe to retry.")
        unknown = [name for name in self.binds if name not in self.arguments.model_fields]
        if unknown:
            raise ValueError(f"{self.name} binds {unknown}, which its argument model does not have.")

    @property
    def group(self) -> str:
        """The part before the dot: a gateway name, or the name of a set of local tools."""
        return self.name.split(".", 1)[0]

    @property
    def gateway(self) -> str | None:
        """The MCP server that runs the tool. None for a local tool."""
        return None if self.local else self.group

    @property
    def model_name(self) -> str:
        """The name a model calls the tool by. Model providers do not allow a dot in a tool name."""
        return self.name.split(".", 1)[1]

    @property
    def writes(self) -> bool:
        return self.effect == "write"

    def parse_arguments(self, arguments: dict[str, Any]) -> BaseModel:
        """The arguments as the tool's argument model. Raises pydantic's ValidationError."""
        return self.arguments.model_validate(arguments)

    def parse_result(self, data: Any) -> Any:
        """The data as the declared result type. Raises pydantic's ValidationError."""
        return _adapter(self.name, self.result).validate_python(data)

    def result_schema(self) -> dict[str, Any]:
        return _adapter(self.name, self.result).json_schema()

    def argument_schema(self, without: Iterable[str] = ()) -> dict[str, Any]:
        """The JSON schema of the arguments, with the named fields left out."""
        schema = self.arguments.model_json_schema()
        schema.pop("title", None)
        schema.pop("description", None)
        for name in without:
            schema.get("properties", {}).pop(name, None)
            if name in schema.get("required", []):
                schema["required"] = [r for r in schema["required"] if r != name]
        return schema

    def model_tool(self, run_bound: bool) -> dict[str, Any]:
        """The definition a model is bound to, for `model.bind_tools(...)`.

        A caller that works on one household is not offered the values the run
        supplies, so the model cannot even name another household.
        """
        return {
            "type": "function",
            "function": {
                "name": self.model_name,
                "description": self.description,
                "parameters": self.argument_schema(self.binds if run_bound else ()),
            },
        }


@cache
def _adapter(name: str, result: Any) -> TypeAdapter:
    return TypeAdapter(result)


def problems(error: ValidationError) -> str:
    """A validation error as one plain line a model or a person can act on."""
    return "; ".join(f"{'.'.join(str(p) for p in e['loc']) or 'arguments'}: {e['msg']}" for e in error.errors())


class Catalogue:
    """Every tool, by name. Names are unique, and so are the names models use."""

    def __init__(self, specs: Iterable[ToolSpec]) -> None:
        self._specs: dict[str, ToolSpec] = {}
        self._by_model_name: dict[str, ToolSpec] = {}
        for spec in specs:
            if spec.name in self._specs:
                raise ValueError(f"{spec.name} is in the catalogue twice.")
            if spec.model_name in self._by_model_name:
                other = self._by_model_name[spec.model_name].name
                raise ValueError(f"{spec.name} and {other} would both be called {spec.model_name} by a model.")
            self._specs[spec.name] = spec
            self._by_model_name[spec.model_name] = spec

    def __iter__(self) -> Iterator[ToolSpec]:
        return iter(self._specs.values())

    def __len__(self) -> int:
        return len(self._specs)

    def __contains__(self, name: object) -> bool:
        return name in self._specs

    def get(self, name: str) -> ToolSpec | None:
        return self._specs.get(name)

    def __getitem__(self, name: str) -> ToolSpec:
        return self._specs[name]

    def by_model_name(self, model_name: str) -> ToolSpec | None:
        """The tool a model means. A full catalogue name is accepted too."""
        return self._by_model_name.get(model_name) or self._specs.get(model_name)

    def matching(self, patterns: Iterable[str]) -> list[ToolSpec]:
        """Tools named by scope patterns: an exact name, or "group.*" for a whole group. Catalogue order."""
        patterns = tuple(patterns)
        return [
            spec
            for spec in self
            if any(p == spec.name or (p.endswith(".*") and p[:-2] == spec.group) for p in patterns)
        ]
