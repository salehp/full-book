"""Drafts: idempotent creation, and a release that is impossible without a valid approval token."""

from __future__ import annotations

import sqlite3
import time

import pytest
from conftest import AS_OF, SEED, SIGNING_KEY, call, call_raw
from fastmcp.exceptions import ToolError

from fullbook_gateways.servers import build_servers, reset_all
from fullbook_gateways.tokens import sign_approval

PLAN = {"plan_id": "PLAN-0007-1", "version": 1}


async def make_plan_draft(server, key: str = "run-1:plan", body: str = "# Plan\n\nInvest $105,000.") -> dict:
    return (
        await call(
            server,
            "create_plan_draft",
            **PLAN,
            title="Plan for The Adeyemi-Clarke household",
            body_markdown=body,
            idempotency_key=key,
        )
    )["data"]


def token_for(*draft_ids: str, key: str = SIGNING_KEY, **changes) -> str:
    payload = {**PLAN, "draft_ids": list(draft_ids), "approver": "advisor-1", "exp": int(time.time()) + 600}
    return sign_approval({**payload, **changes}, key)


async def refused(server, draft_id: str, token: str, reason: str) -> None:
    with pytest.raises(ToolError, match=f"Release refused.*{reason}"):
        await call_raw(server, "release_draft", {"draft_id": draft_id, "approval_token": token})
    assert (await call(server, "get_draft", draft_id=draft_id))["data"]["status"] == "draft"


async def test_same_idempotency_key_returns_the_same_draft_and_makes_no_second_one(fresh_servers, tmp_path):
    drafts = fresh_servers["drafts"]
    first = await make_plan_draft(drafts)
    again = await make_plan_draft(drafts, body="A different body sent on a retry.")
    assert again == first
    assert first["draft_id"].startswith("DRF-") and first["kind"] == "plan" and first["status"] == "draft"

    other = await make_plan_draft(drafts, key="run-2:plan")
    assert other["draft_id"] != first["draft_id"]

    with sqlite3.connect(tmp_path / "drafts.sqlite") as conn:
        assert conn.execute("SELECT count(*) FROM drafts").fetchone()[0] == 2


async def test_meeting_invite_draft_is_idempotent_too(fresh_servers):
    arguments = {
        **PLAN,
        "household_id": "HH-0007",
        "body_markdown": "Shall we meet?",
        "idempotency_key": "run-1:invite",
    }
    first = (await call(fresh_servers["drafts"], "create_meeting_invite_draft", **arguments))["data"]
    again = (await call(fresh_servers["drafts"], "create_meeting_invite_draft", **arguments))["data"]
    assert first == again
    assert (first["kind"], first["title"]) == ("meeting_invite", "Meeting invitation for household HH-0007")


async def test_release_is_refused_without_a_token(fresh_servers):
    draft = await make_plan_draft(fresh_servers["drafts"])
    await refused(fresh_servers["drafts"], draft["draft_id"], "", "missing or malformed")
    # The argument left out altogether is refused the same way, by the store's own check.
    with pytest.raises(ToolError, match=r"Release refused.*missing or malformed"):
        await call_raw(fresh_servers["drafts"], "release_draft", {"draft_id": draft["draft_id"]})
    assert (await call(fresh_servers["drafts"], "get_draft", draft_id=draft["draft_id"]))["data"]["status"] == "draft"
    await refused(fresh_servers["drafts"], draft["draft_id"], "not-a-token", "missing or malformed")


async def test_release_is_refused_with_a_tampered_token(fresh_servers):
    drafts = fresh_servers["drafts"]
    draft = await make_plan_draft(drafts)
    body, signature = token_for(draft["draft_id"]).split(".")
    # A changed signature.
    flipped = signature[:-2] + ("BB" if signature.endswith("AA") else "AA")
    await refused(drafts, draft["draft_id"], f"{body}.{flipped}", "signature does not match")
    # A changed payload: this draft's id under a signature made for another draft.
    other_signature = token_for("DRF-SOMETHING-ELSE").split(".")[1]
    await refused(drafts, draft["draft_id"], f"{body}.{other_signature}", "signature does not match")


async def test_release_is_refused_with_a_token_signed_by_another_key(fresh_servers):
    draft = await make_plan_draft(fresh_servers["drafts"])
    await refused(
        fresh_servers["drafts"],
        draft["draft_id"],
        token_for(draft["draft_id"], key="not-the-key"),
        "signature does not match",
    )


async def test_release_is_refused_with_an_expired_token(fresh_servers):
    draft = await make_plan_draft(fresh_servers["drafts"])
    expired = token_for(draft["draft_id"], exp=int(time.time()) - 1)
    await refused(fresh_servers["drafts"], draft["draft_id"], expired, "expired")


async def test_release_is_refused_when_the_token_does_not_cover_this_draft(fresh_servers):
    draft = await make_plan_draft(fresh_servers["drafts"])
    await refused(fresh_servers["drafts"], draft["draft_id"], token_for("DRF-ANOTHER"), "does not cover this draft")
    await refused(
        fresh_servers["drafts"],
        draft["draft_id"],
        token_for(draft["draft_id"], version=2),
        "different plan or plan version",
    )
    await refused(
        fresh_servers["drafts"],
        draft["draft_id"],
        token_for(draft["draft_id"], plan_id="PLAN-0031-1"),
        "different plan or plan version",
    )


async def test_release_is_accepted_with_a_good_token_and_is_then_unchanged(fresh_servers):
    drafts = fresh_servers["drafts"]
    plan = await make_plan_draft(drafts)
    invite = (
        await call(
            drafts,
            "create_meeting_invite_draft",
            **PLAN,
            household_id="HH-0007",
            body_markdown="Shall we meet?",
            idempotency_key="run-1:invite",
        )
    )["data"]
    token = token_for(plan["draft_id"], invite["draft_id"])

    released = await call(drafts, "release_draft", draft_id=plan["draft_id"], approval_token=token)
    data = released["data"]
    assert (data["status"], data["released_by"]) == ("released", "advisor-1")
    assert data["released_at"] is not None
    assert {k: data[k] for k in ("draft_id", "title", "body_markdown", "created_at")} == {
        k: plan[k] for k in ("draft_id", "title", "body_markdown", "created_at")
    }
    assert released["evidence"][0]["value"].startswith("Released by advisor-1 on ")

    # Releasing again returns it unchanged, even when another approver's token is used.
    again = await call(
        drafts,
        "release_draft",
        draft_id=plan["draft_id"],
        approval_token=token_for(plan["draft_id"], approver="supervisor-1"),
    )
    assert again["data"] == data
    assert (await call(drafts, "get_draft", draft_id=plan["draft_id"]))["data"] == data

    # The same token covers the invitation, which is still a draft until it is released.
    assert (await call(drafts, "get_draft", draft_id=invite["draft_id"]))["data"]["status"] == "draft"
    assert (await call(drafts, "release_draft", draft_id=invite["draft_id"], approval_token=token))["data"][
        "status"
    ] == "released"


async def test_an_already_released_draft_still_needs_a_valid_token(fresh_servers):
    drafts = fresh_servers["drafts"]
    plan = await make_plan_draft(drafts)
    await call(drafts, "release_draft", draft_id=plan["draft_id"], approval_token=token_for(plan["draft_id"]))
    with pytest.raises(ToolError, match="Release refused"):
        await call_raw(drafts, "release_draft", {"draft_id": plan["draft_id"], "approval_token": ""})


async def test_drafts_persist_across_a_restart_and_reset_clears_them(fresh_servers, tmp_path):
    draft = await make_plan_draft(fresh_servers["drafts"])
    restarted = build_servers(tmp_path, SEED, AS_OF)
    assert (await call(restarted["drafts"], "get_draft", draft_id=draft["draft_id"]))["data"] == draft

    reset_all(tmp_path, SEED, AS_OF)
    with pytest.raises(ToolError, match="No draft with id"):
        await call_raw(restarted["drafts"], "get_draft", {"draft_id": draft["draft_id"]})
    accounts = (await call(restarted["banking"], "get_accounts", household_id="HH-0007"))["data"]
    assert accounts["total_liquid_cash"] == 214_000.00


async def test_a_store_built_from_another_seed_is_rebuilt(tmp_path):
    other = build_servers(tmp_path, SEED + 1, AS_OF)
    before = (await call(other["profile"], "get_profile", household_id="HH-0001"))["data"]
    ours = build_servers(tmp_path, SEED, AS_OF)
    after = (await call(ours["profile"], "get_profile", household_id="HH-0001"))["data"]
    assert before != after
