"""Small models added for the backend core. They are not API response shapes."""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field


class RunContext(BaseModel):
    """Which run, plan and household a piece of work belongs to.

    Every tool call, policy decision and audit event carries one.
    """

    run_id: str
    plan_id: str | None = None
    household_id: str | None = None
    # The person who started this piece of work, when a person did. The audit
    # writer copies it onto every row written under this context. The id comes
    # from the API's identity check, never from a model.
    user_id: str | None = None


class NewAuditEvent(BaseModel):
    """An audit event before the store has given it an id and a time."""

    run_id: str
    plan_id: str | None = None
    household_id: str | None = None
    actor: str
    user_id: str | None = None
    kind: str
    title: str
    payload: dict[str, Any] = Field(default_factory=dict)
    duration_ms: int | None = None
    tokens_in: int | None = None
    tokens_out: int | None = None
    cost_usd: float | None = None
    ts: datetime | None = None  # left empty, the store uses the current time
