"""Pieces every domain server shares."""

from __future__ import annotations

from typing import Annotated

from fastmcp.exceptions import ToolError
from mcp.types import ToolAnnotations
from pydantic import Field

HouseholdId = Annotated[str, Field(description="Household id, for example HH-0007.")]

# Hints for clients. The backend does not trust them; its own scopes decide.
READ_ONLY = ToolAnnotations(read_only_hint=True, destructive_hint=False, idempotent_hint=True, open_world_hint=False)
WRITES_DRAFT = ToolAnnotations(
    read_only_hint=False, destructive_hint=False, idempotent_hint=True, open_world_hint=False
)


class NotFound(LookupError):
    """The store has no record with that id."""


def unknown(kind: str, value: str, domain: str) -> ToolError:
    """The MCP tool error for an id the domain does not know."""
    return ToolError(f"No {kind} with id {value!r} in the {domain} records.")


# A portfolio is named by its id and nothing else. The app's tool catalogue
# holds the same pattern, and a conformance test compares the two.
PORTFOLIO_ID_PATTERN = r"^[A-Z0-9][A-Z0-9-]{1,15}$"
