"""Result models for the local tools. Gateway results are in `fullbook.domain.gateway_types`."""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from fullbook.domain.models import RuleResult


class ProposalResult(BaseModel):
    """What propose_recommendation returns to the model."""

    accepted: bool
    recommendation_id: str | None = None
    results: list[RuleResult]  # every rule that was evaluated; a refusal is the last one


class ToolAck(BaseModel):
    """What add_finding, add_open_question and finish return to the model."""

    ok: bool = True
    statement_ids: list[str] = Field(default_factory=list)
    message: str | None = None


class ToolSummary(BaseModel):
    """One line about a tool the caller may use."""

    name: str  # the name to call it by
    tool: str  # its name in the catalogue, for example planning.project_plan
    description: str


class ToolMatches(BaseModel):
    """What find_tools returns. Only read tools inside the caller's own scope are ever listed."""

    query: str
    tools: list[ToolSummary]
    note: str


class ToolDescription(BaseModel):
    """What describe_tool returns: how to call one tool and what comes back."""

    name: str
    tool: str
    description: str
    arguments: dict[str, Any]  # JSON schema of the arguments
    returns: str  # one sentence about the result
    result: dict[str, Any]  # JSON schema of the data returned
