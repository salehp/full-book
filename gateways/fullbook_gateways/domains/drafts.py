"""Drafts: the plan document and the meeting invitation.

This is the only domain that writes. It can create a draft, and it can mark a
draft as released when it is given a valid approval token. It checks the token
itself, so a release is impossible without an approval even if the app's own
check were skipped.

Nothing is sent to a customer in this demo. "Released" is a recorded status.
"""

from __future__ import annotations

import hashlib
import sqlite3
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from pydantic import Field

from ..config import signing_key
from ..shapes import Draft, Envelope, Evidence
from ..storage import connect
from ..text import long_date
from ..tokens import ApprovalTokenError, verify_approval
from .common import READ_ONLY, WRITES_DRAFT, HouseholdId, NotFound, unknown

DOMAIN = "drafts"
# The tools here that change something. The caller check lets only the app's
# release code call them. A test compares this list with the tools' own hints.
WRITE_TOOLS = ("create_plan_draft", "create_meeting_invite_draft", "release_draft")

SCHEMA = """
CREATE TABLE IF NOT EXISTS drafts (
    draft_id TEXT PRIMARY KEY,
    idempotency_key TEXT NOT NULL UNIQUE,
    kind TEXT NOT NULL CHECK (kind IN ('plan', 'meeting_invite')),
    plan_id TEXT NOT NULL,
    version INTEGER NOT NULL,
    household_id TEXT,
    status TEXT NOT NULL CHECK (status IN ('draft', 'released')),
    title TEXT NOT NULL,
    body_markdown TEXT NOT NULL,
    created_at TEXT NOT NULL,
    released_at TEXT,
    released_by TEXT
)
"""


class ReleaseRefused(PermissionError):
    """The approval token does not allow this release."""


class DraftsStore:
    def __init__(self, path: Path) -> None:
        self.path = path
        self.ensure()

    def ensure(self) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        with connect(self.path) as conn:
            conn.execute(SCHEMA)

    def clear(self) -> None:
        self.ensure()
        with connect(self.path) as conn:
            conn.execute("DELETE FROM drafts")

    def create(
        self,
        kind: str,
        plan_id: str,
        version: int,
        title: str,
        body_markdown: str,
        idempotency_key: str,
        household_id: str | None = None,
    ) -> Draft:
        """Create a draft, or return the one already made with this idempotency key."""
        draft_id = "DRF-" + hashlib.sha256(idempotency_key.encode("utf-8")).hexdigest()[:12].upper()
        with connect(self.path) as conn:
            conn.execute(
                """
                INSERT INTO drafts (draft_id, idempotency_key, kind, plan_id, version, household_id,
                                    status, title, body_markdown, created_at)
                VALUES (?, ?, ?, ?, ?, ?, 'draft', ?, ?, ?)
                ON CONFLICT (idempotency_key) DO NOTHING
                """,
                (
                    draft_id,
                    idempotency_key,
                    kind,
                    plan_id,
                    version,
                    household_id,
                    title,
                    body_markdown,
                    datetime.now(UTC).isoformat(),
                ),
            )
            row = conn.execute("SELECT * FROM drafts WHERE idempotency_key = ?", (idempotency_key,)).fetchone()
        return _draft(row)

    def get(self, draft_id: str) -> Draft:
        with connect(self.path) as conn:
            row = conn.execute("SELECT * FROM drafts WHERE draft_id = ?", (draft_id,)).fetchone()
        if row is None:
            raise NotFound(draft_id)
        return _draft(row)

    def release(self, draft_id: str, approval_token: str, key: str) -> Draft:
        """Mark a draft as released. Refuses unless the token is valid for this draft."""
        draft = self.get(draft_id)
        try:
            approval = verify_approval(approval_token, key)
        except ApprovalTokenError as exc:
            raise ReleaseRefused(str(exc)) from None
        if draft_id not in approval["draft_ids"]:
            raise ReleaseRefused("The approval token does not cover this draft.")
        if approval["plan_id"] != draft.plan_id or str(approval["version"]) != str(draft.version):
            raise ReleaseRefused("The approval token is for a different plan or plan version.")
        if draft.status == "released":
            return draft  # already released: return it unchanged
        with connect(self.path) as conn:
            conn.execute(
                """
                UPDATE drafts SET status = 'released', released_at = ?, released_by = ?
                WHERE draft_id = ? AND status = 'draft'
                """,
                (datetime.now(UTC).isoformat(), str(approval["approver"]), draft_id),
            )
        return self.get(draft_id)


def _draft(row: sqlite3.Row) -> Draft:
    return Draft(
        draft_id=row["draft_id"],
        kind=row["kind"],
        plan_id=row["plan_id"],
        version=row["version"],
        status=row["status"],
        title=row["title"],
        body_markdown=row["body_markdown"],
        created_at=datetime.fromisoformat(row["created_at"]),
        released_at=datetime.fromisoformat(row["released_at"]) if row["released_at"] else None,
        released_by=row["released_by"],
    )


def _evidence(draft: Draft) -> Evidence:
    what = "Plan document" if draft.kind == "plan" else "Meeting invitation"
    if draft.status == "released" and draft.released_at:
        value = f"Released by {draft.released_by} on {long_date(draft.released_at.date())}. Title: {draft.title}"
        as_of = draft.released_at.date()
    else:
        value = f"Draft, not released. Title: {draft.title}"
        as_of = draft.created_at.date()
    return Evidence(
        ref=f"drafts:draft:{draft.draft_id}",
        label=f"{what} for plan {draft.plan_id} version {draft.version}",
        value=value,
        source=DOMAIN,
        as_of=as_of,
    )


PlanId = Annotated[str, Field(description="Plan id, for example PLAN-0007-1.", min_length=1)]
Version = Annotated[int, Field(description="Plan version, starting at 1.", ge=1)]
Body = Annotated[str, Field(description="The text of the draft, in Markdown.", min_length=1)]
IdempotencyKey = Annotated[
    str,
    Field(
        description="A key that names this one draft. Sending the same key again returns the same draft.",
        min_length=1,
    ),
]
DraftId = Annotated[str, Field(description="Draft id, for example DRF-1A2B3C4D5E6F.")]


def build_server(store: DraftsStore) -> FastMCP:
    mcp = FastMCP(
        "Harbourline drafts",
        instructions=(
            "Holds plan documents and meeting invitations as drafts. A draft is released only with an "
            "approval token issued when a licensed advisor approves. Nothing here sends anything to a "
            "customer, places a trade or moves money."
        ),
    )

    @mcp.tool(annotations=WRITES_DRAFT)
    def create_plan_draft(
        plan_id: PlanId,
        version: Version,
        title: Annotated[str, Field(description="Title of the plan document.", min_length=1)],
        body_markdown: Body,
        idempotency_key: IdempotencyKey,
    ) -> Envelope[Draft]:
        """Save a plan document as a draft for an advisor to review. Nothing is sent to the customer."""
        draft = store.create("plan", plan_id, version, title, body_markdown, idempotency_key)
        return Envelope[Draft](data=draft, evidence=[_evidence(draft)])

    @mcp.tool(annotations=WRITES_DRAFT)
    def create_meeting_invite_draft(
        plan_id: PlanId,
        version: Version,
        household_id: HouseholdId,
        body_markdown: Body,
        idempotency_key: IdempotencyKey,
    ) -> Envelope[Draft]:
        """Save a meeting invitation as a draft for an advisor to review. Nothing is sent to the customer."""
        draft = store.create(
            "meeting_invite",
            plan_id,
            version,
            f"Meeting invitation for household {household_id}",
            body_markdown,
            idempotency_key,
            household_id=household_id,
        )
        return Envelope[Draft](data=draft, evidence=[_evidence(draft)])

    @mcp.tool(annotations=WRITES_DRAFT)
    def release_draft(
        draft_id: DraftId,
        approval_token: Annotated[
            str | None,
            Field(description="The signed approval token issued when an advisor approved this plan version."),
        ] = None,
    ) -> Envelope[Draft]:
        """Mark a draft as released. Refused without a valid approval token that names this draft."""
        # The token is optional in the schema so that a call without one gets
        # this server's own refusal, in words, and not a schema error.
        try:
            draft = store.release(draft_id, approval_token or "", signing_key())
        except NotFound:
            raise unknown("draft", draft_id, DOMAIN) from None
        except ReleaseRefused as exc:
            raise ToolError(f"Release refused. {exc}") from None
        return Envelope[Draft](data=draft, evidence=[_evidence(draft)])

    @mcp.tool(annotations=READ_ONLY)
    def get_draft(draft_id: DraftId) -> Envelope[Draft]:
        """Get a draft or released document by id, with its status."""
        try:
            draft = store.get(draft_id)
        except NotFound:
            raise unknown("draft", draft_id, DOMAIN) from None
        return Envelope[Draft](data=draft, evidence=[_evidence(draft)])

    return mcp
