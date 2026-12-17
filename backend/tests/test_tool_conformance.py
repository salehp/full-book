"""Conformance: the catalogue against the real MCP servers.

The test builds the six servers from the gateways project, asks each one for
its tools over MCP, and compares what it lists with the catalogue: the names,
the argument schemas with their defaults and bounds, the read-only hints, and
the output schemas. If either side changes alone, this fails.
"""

from __future__ import annotations

from typing import Any

import pytest
from fastmcp import Client
from pydantic import TypeAdapter

from fullbook.domain.gateway_types import Evidence
from fullbook.tools.catalogue import CATALOGUE, GATEWAY_TOOLS

from .test_agents_support import gateway_servers

DOMAINS = ("banking", "profile", "planning", "products", "scoring", "drafts")
# Keys that describe a schema to a reader and do not change what it accepts.
WORDS_ONLY = ("title", "description")


def plain(schema: Any, definitions: dict[str, Any] | None = None) -> Any:
    """A JSON schema with its `$ref`s written out and its titles and descriptions removed."""
    if isinstance(schema, list):
        return [plain(item, definitions) for item in schema]
    if not isinstance(schema, dict):
        return schema
    definitions = schema.get("$defs", definitions) or {}
    if "$ref" in schema:
        return plain(definitions[schema["$ref"].rsplit("/", 1)[-1]], definitions)
    out = {}
    for key, value in schema.items():
        if key in WORDS_ONLY or key == "$defs":
            continue
        if key == "properties":
            out[key] = {name: plain(item, definitions) for name, item in value.items()}
        elif key == "required":
            out[key] = sorted(value)
        else:
            out[key] = plain(value, definitions)
    return out


@pytest.fixture
async def listed(tmp_path) -> dict[str, Any]:
    """Every tool the real servers list, by catalogue name."""
    servers = gateway_servers(tmp_path)
    assert tuple(servers) == DOMAINS
    tools = {}
    for domain, server in servers.items():
        async with Client(server) as client:  # listing tools needs no caller token; calling one does
            for tool in await client.list_tools():
                tools[f"{domain}.{tool.name}"] = tool
    return tools


async def test_the_catalogue_and_the_servers_list_the_same_tools(listed):
    assert sorted(listed) == sorted(spec.name for spec in GATEWAY_TOOLS)
    assert len(listed) == 13
    # No local tool pretends to be on a server, and every gateway tool has a server.
    assert {spec.gateway for spec in GATEWAY_TOOLS} == set(DOMAINS)
    assert all(spec.gateway is None for spec in CATALOGUE if spec.local)


async def test_argument_schemas_defaults_and_bounds_match(listed):
    for spec in GATEWAY_TOOLS:
        ours, theirs = plain(spec.argument_schema()), plain(listed[spec.name].input_schema)
        ours.setdefault("required", [])
        theirs.setdefault("required", [])
        assert ours == theirs, spec.name
    # The comparison is of real bounds, not of two empty schemas.
    limit = plain(CATALOGUE["banking.list_transactions"].argument_schema())["properties"]["limit"]
    assert limit == {"default": 20, "maximum": 200, "minimum": 1, "type": "integer"}
    assert plain(listed["planning.project_plan"].input_schema)["properties"]["years"]["maximum"] == 40
    assert plain(listed["drafts.create_plan_draft"].input_schema)["properties"]["version"]["minimum"] == 1


async def test_read_only_hints_match_what_the_catalogue_says_a_tool_may_change(listed):
    for spec in GATEWAY_TOOLS:
        hints = listed[spec.name].annotations
        assert hints.read_only_hint is (spec.effect == "read"), spec.name
        assert hints.destructive_hint is False and hints.open_world_hint is False, spec.name
        if spec.retry_safe:  # we only try again what the server itself says is idempotent
            assert hints.idempotent_hint is True, spec.name
    assert sorted(name for name, tool in listed.items() if not tool.annotations.read_only_hint) == sorted(
        spec.name for spec in CATALOGUE if spec.writes
    )


async def test_output_schemas_match_the_result_models(listed):
    evidence = plain(TypeAdapter(Evidence).json_schema())
    for spec in GATEWAY_TOOLS:
        published = listed[spec.name].output_schema
        assert published, f"{spec.name} publishes no output schema"
        theirs = plain(published)
        assert theirs["type"] == "object" and theirs["required"] == ["data", "evidence"], spec.name
        assert theirs["properties"]["data"] == plain(spec.result_schema()), spec.name
        assert theirs["properties"]["evidence"] == {"items": evidence, "type": "array"}, spec.name


async def test_a_change_on_either_side_would_be_caught(listed):
    """The comparison has teeth: each kind of drift makes the two sides unequal."""
    spec = CATALOGUE["banking.list_transactions"]
    ours = plain(spec.argument_schema())
    theirs = plain(listed[spec.name].input_schema)
    assert ours == theirs
    for change in (
        lambda s: s["properties"]["limit"].update(maximum=500),  # a bound
        lambda s: s["properties"]["limit"].update(default=50),  # a default
        lambda s: s["properties"].pop("category"),  # an argument removed
        lambda s: s["properties"].update(since={"type": "string"}),  # an argument added
        lambda s: s["required"].clear(),  # a needed argument made optional
        lambda s: s.pop("additionalProperties"),  # unknown arguments allowed
    ):
        drifted = plain(listed[spec.name].input_schema)
        change(drifted)
        assert drifted != ours
    result = plain(spec.result_schema())
    drifted = plain(listed[spec.name].output_schema)["properties"]["data"]
    assert drifted == result
    drifted["items"]["properties"]["amount"]["type"] = "string"
    assert drifted != result
