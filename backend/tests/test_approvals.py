"""Approval tokens, what an approval is bound to, and advisor edits."""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import re
from datetime import UTC, datetime
from pathlib import Path

import pytest

import fullbook
from fullbook.domain.models import (
    CheckerVerdict,
    Edit,
    Lane,
    ModelInfo,
    Plan,
    PlanStatus,
    Recommendation,
    RuleOutcome,
)
from fullbook.governance import approvals
from fullbook.governance.approvals import (
    ApprovalTokenError,
    EditError,
    NotApproved,
    apply_edits,
    approval_id_for,
    binding_problem,
    issue_approval_token,
    validate_edits,
    verify_approval_token,
)
from fullbook.governance.lane import lane_for_plan
from fullbook.governance.policy import ProposeRecommendation, decide
from fullbook.stores import memory_stores

from .factories import SUPERVISOR, forged_token, make_approval, make_plan

KEY = "test-signing-key"
NOW = 1_800_000_000.0


def token(**changes) -> str:
    fields = dict(
        plan_id="PLAN-0007-1", version=1, draft_ids=["DRF-a", "DRF-b"], approver="advisor-1", key=KEY, now=NOW
    )
    return forged_token(**{**fields, **changes})


def test_a_good_token_verifies():
    claims = verify_approval_token(token(), KEY, now=NOW + 60, plan_id="PLAN-0007-1", version=1, draft_id="DRF-b")
    assert claims.approver == "advisor-1"
    assert claims.draft_ids == ["DRF-a", "DRF-b"]
    assert claims.exp == int(NOW) + 600  # ten minutes


def test_the_token_has_exactly_the_contract_format():
    body_part, signature_part = token().split(".")
    body = base64.urlsafe_b64decode(body_part)
    assert set(json.loads(body)) == {
        "plan_id", "version", "draft_ids", "approver", "approver_role", "approval_id", "exp",
    }  # fmt: skip
    expected = hmac.new(KEY.encode(), body, hashlib.sha256).digest()
    assert base64.urlsafe_b64decode(signature_part) == expected


def test_a_tampered_token_is_refused():
    body_part, signature_part = token().split(".")
    claims = json.loads(base64.urlsafe_b64decode(body_part))
    claims["plan_id"] = "PLAN-0042-1"
    forged_body = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode()
    with pytest.raises(ApprovalTokenError, match="signature"):
        verify_approval_token(f"{forged_body}.{signature_part}", KEY, now=NOW)
    # Raising the role in the claims breaks the signature too.
    claims = {**json.loads(base64.urlsafe_b64decode(body_part)), "approver_role": "supervisor"}
    promoted = base64.urlsafe_b64encode(json.dumps(claims).encode()).decode()
    with pytest.raises(ApprovalTokenError, match="signature"):
        verify_approval_token(f"{promoted}.{signature_part}", KEY, now=NOW)
    with pytest.raises(ApprovalTokenError, match="signature"):
        verify_approval_token(token(key="another-key"), KEY, now=NOW)
    for junk in ("", "abc", "a.b.c", "!!!.???", f"{body_part}."):
        with pytest.raises(ApprovalTokenError):
            verify_approval_token(junk, KEY, now=NOW)


def test_an_expired_token_is_refused():
    assert verify_approval_token(token(), KEY, now=NOW + 600)
    with pytest.raises(ApprovalTokenError, match="expired"):
        verify_approval_token(token(), KEY, now=NOW + 601)


def test_a_token_for_the_wrong_plan_version_or_draft_is_refused():
    with pytest.raises(ApprovalTokenError, match="PLAN-0007-1, not PLAN-0031-1"):
        verify_approval_token(token(), KEY, now=NOW, plan_id="PLAN-0031-1")
    with pytest.raises(ApprovalTokenError, match="version 1, not version 2"):
        verify_approval_token(token(), KEY, now=NOW, version=2)
    with pytest.raises(ApprovalTokenError, match="DRF-z"):
        verify_approval_token(token(), KEY, now=NOW, draft_id="DRF-z")


def test_one_approval_id_for_each_plan():
    assert approval_id_for("PLAN-0007-1") == "APR-0007-1"


# ---- a token comes only from a stored approval ------------------------------------


async def issue(store, **changes) -> str:
    fields = dict(plan_id="PLAN-0007-1", version=1, draft_ids=["DRF-a"], key=KEY, now=NOW)
    return await issue_approval_token(store, **{**fields, **changes})


async def test_no_token_without_a_stored_approval():
    store = memory_stores().approvals
    with pytest.raises(NotApproved, match="no stored approval"):
        await issue(store)

    await store.record(make_approval("PLAN-0007-1", approval_id="APR-0007-1", approver=SUPERVISOR))
    claims = verify_approval_token(await issue(store), KEY, now=NOW, plan_id="PLAN-0007-1", version=1, draft_id="DRF-a")
    # Who approved comes from the stored record. The caller cannot say who it was.
    assert (claims.approver, claims.approver_role, claims.approval_id) == ("supervisor-1", "supervisor", "APR-0007-1")
    assert claims.exp == int(NOW) + 600
    assert (verify_approval_token(await issue(store, lifetime_seconds=30), KEY, now=NOW)).exp == int(NOW) + 30


async def test_no_token_for_a_rejection_another_version_another_plan_or_no_drafts():
    store = memory_stores().approvals
    await store.record(make_approval("PLAN-0007-1", decision="rejected"))
    with pytest.raises(NotApproved, match="rejected, not approved"):
        await issue(store)

    await store.record(make_approval("PLAN-0031-1", version=2))
    with pytest.raises(NotApproved, match="for version 2, not version 1"):
        await issue(store, plan_id="PLAN-0031-1")
    with pytest.raises(NotApproved, match="no stored approval"):
        await issue(store, plan_id="PLAN-0042-1")
    with pytest.raises(NotApproved, match="No drafts"):
        await issue(store, plan_id="PLAN-0031-1", version=2, draft_ids=[])
    assert await issue(store, plan_id="PLAN-0031-1", version=2)


def test_the_app_mints_tokens_in_one_place_only():
    """Nothing signs an approval token except `issue_approval_token`, and only the release step calls that.

    The transport signs a different token with a different key: the caller
    token that tells a gateway who is calling. It never touches the approval key.
    """
    assert not hasattr(approvals, "sign_approval_token")  # no public function signs a token
    package = Path(fullbook.__file__).parent
    signers, issuers = [], []
    for path in sorted(package.rglob("*.py")):
        source = path.read_text(encoding="utf-8")
        name = path.relative_to(package).as_posix()
        if re.search(r"\b_sign_claims\(|\bhmac\.new\(", source):
            signers.append(name)
        if re.search(r"\bissue_approval_token\(", source):
            issuers.append(name)
    assert signers == ["governance/approvals.py", "tools/transport.py"]
    transport = (package / "tools" / "transport.py").read_text(encoding="utf-8")
    assert "approval_signing_key" not in transport and "_sign_claims" not in transport
    assert issuers == ["agents/plan_graph/release.py", "governance/approvals.py"]
    body = (package / "governance" / "approvals.py").read_text(encoding="utf-8")
    assert body.count("_sign_claims(") == 2  # its definition, and the one call inside issue_approval_token


# ---- an approval is for what was on screen ------------------------------------------


def test_an_approval_must_name_the_stored_version_and_drafts():
    plan = make_plan("PLAN-0007-1", "HH-0007", "run-1", version=2, draft_id="DRF-a", invite_draft_id="DRF-b")
    assert binding_problem(plan, 2, ["DRF-a", "DRF-b"]) is None
    assert binding_problem(plan, 2, ["DRF-b", "DRF-a"]) is None  # the order does not matter
    assert "Version 1 was reviewed and the plan is now at version 2" in binding_problem(plan, 1, ["DRF-a", "DRF-b"])
    for drafts in (["DRF-a"], ["DRF-a", "DRF-b", "DRF-c"], ["DRF-a", "DRF-x"], []):
        assert "not the ones that were reviewed" in binding_problem(plan, 2, drafts)
    assert "does not say" in binding_problem(plan, None, ["DRF-a", "DRF-b"])
    assert "does not say" in binding_problem(plan, 2, None)


# ---- advisor edits ---------------------------------------------------------


async def hh0007_plan(world) -> Plan:
    """HH-0007 as the planner leaves it: $105,000 in Balanced Growth, after one refusal."""
    ctx = world.tools.policy_context(world.run())
    refused = await decide(
        ProposeRecommendation(household_id="HH-0007", kind="invest_cash", amount=180_000, portfolio_id="MP-BAL"), ctx
    )
    accepted = await decide(
        ProposeRecommendation(household_id="HH-0007", kind="invest_cash", amount=105_000, portfolio_id="MP-BAL"), ctx
    )
    now = datetime(2026, 12, 15, 7, 0, tzinfo=UTC)
    return Plan(
        plan_id="PLAN-0007-1",
        household_id="HH-0007",
        household_name="The Adeyemi-Clarke household",
        run_id="run-0007",
        status=PlanStatus.ready,
        lane=Lane.fast,
        headline="Invest $105,000 in Balanced Growth",
        recommendations=[
            Recommendation(
                recommendation_id="REC-1",
                kind="invest_cash",
                title="Invest $105,000 in Balanced Growth",
                amount=105_000,
                portfolio_id="MP-BAL",
                portfolio_name="Balanced Growth",
                rationale=[],
                rule_results=accepted.results,
                denied_attempts=refused.denials,
            ),
            Recommendation(
                recommendation_id="REC-2",
                kind="consolidate_held_away",
                title="Discuss bringing the money held at Larkspur Securities to the bank",
                amount=60_000,
                rationale=[],
                rule_results=[],
            ),
        ],
        model=ModelInfo(provider="scripted", model="scripted-1", scripted=True),
        created_at=now,
        updated_at=now,
    )


async def test_an_advisor_raising_hh0007_to_150000_is_refused_by_the_cash_floor(world):
    plan = await hh0007_plan(world)
    edits = [Edit(recommendation_id="REC-1", field="amount", old=105_000, new=150_000)]
    check = await validate_edits(plan, edits, world.tools.policy_context(world.run()))
    assert not check.allowed
    refusal = [r for r in check.response.results if r.outcome == RuleOutcome.deny]
    assert [r.rule_id for r in refusal] == ["R3-cash-floor"]
    assert refusal[0].max_allowed == 107_200
    with pytest.raises(EditError):
        apply_edits(plan, edits, check, editor="advisor-1")


async def test_a_valid_edit_is_applied_and_bumps_the_version(world):
    plan = await hh0007_plan(world)
    edits = [
        Edit(recommendation_id="REC-1", field="amount", old=105_000, new=90_000),
        Edit(recommendation_id="REC-1", field="portfolio_id", old="MP-BAL", new="MP-CON"),
        Edit(recommendation_id="REC-2", field="remove"),
    ]
    check = await validate_edits(plan, edits, world.tools.policy_context(world.run()))
    assert check.allowed

    later = datetime(2026, 12, 15, 9, 30, tzinfo=UTC)
    edited = apply_edits(plan, edits, check, editor="advisor-1", now=later)
    assert edited.version == 2 and plan.version == 1
    assert edited.updated_at == later
    assert [r.recommendation_id for r in edited.recommendations] == ["REC-1"]
    line = edited.recommendations[0]
    assert (line.amount, line.portfolio_id, line.portfolio_name) == (90_000, "MP-CON", "Conservative Income")
    assert line.title == "Invest $90,000 in Conservative Income"
    assert line.edited_by == "advisor-1"
    assert next(r for r in line.rule_results if r.rule_id == "R3-cash-floor").facts["amount"] == 90_000
    assert len(line.denied_attempts) == 1  # the planning history is kept


async def test_an_edit_to_an_unsuitable_portfolio_is_refused(world):
    plan = await hh0007_plan(world)
    edits = [Edit(recommendation_id="REC-1", field="portfolio_id", old="MP-BAL", new="MP-GRO")]
    check = await validate_edits(plan, edits, world.tools.policy_context(world.run()))
    assert not check.allowed
    assert check.response.results[-1].rule_id == "R2-shelf-and-suitability"


async def test_no_edits_leave_the_plan_alone(world):
    plan = await hh0007_plan(world)
    check = await validate_edits(plan, [], world.tools.policy_context(world.run()))
    assert check.allowed and check.response.results == []
    assert apply_edits(plan, [], check, editor="advisor-1") is plan


async def test_edits_that_make_no_sense_are_errors(world):
    plan = await hh0007_plan(world)
    ctx = world.tools.policy_context(world.run())
    with pytest.raises(EditError):
        await validate_edits(plan, [Edit(recommendation_id="REC-9", field="amount", new=1)], ctx)
    with pytest.raises(EditError):
        await validate_edits(plan, [Edit(recommendation_id="REC-1", field="amount", new="lots")], ctx)


async def test_lane_for_a_stored_plan(world):
    plan = await hh0007_plan(world)
    # A plan nobody has checked is not a fast-lane plan.
    assert lane_for_plan(plan).lane == Lane.full_review
    passed = CheckerVerdict(passed=True, statements_checked=12, statements_dropped=0, notes=[])
    assert lane_for_plan(plan.model_copy(update={"checker": passed})).lane == Lane.fast  # one refusal
    failed = CheckerVerdict(passed=False, statements_checked=12, statements_dropped=1, notes=[])
    assert lane_for_plan(plan.model_copy(update={"checker": failed})).lane == Lane.full_review


async def test_at_approval_every_recommendation_is_judged_again_not_only_the_edited_ones(world):
    plan = await hh0007_plan(world)
    ctx = world.tools.policy_context(world.run())
    edits = [Edit(recommendation_id="REC-1", field="amount", old=105_000, new=100_000)]

    only_edited = await validate_edits(plan, edits, ctx)
    everything = await validate_edits(plan, edits, ctx, every=True)
    nothing_edited = await validate_edits(plan, [], ctx, every=True)

    assert set(only_edited.decisions) == {"REC-1"}
    assert set(everything.decisions) == set(nothing_edited.decisions) == {"REC-1", "REC-2"}
    assert everything.edited_ids == {"REC-1"} and nothing_edited.edited_ids == set()
    assert everything.allowed and everything.rulebook_version and everything.refusal is None

    # A line the advisor did not touch is refused when the records no longer support it.
    world.connector.calls.clear()
    plan.recommendations[1].amount = 75_000  # more than the $60,000 the payments on record suggest
    stale = await validate_edits(plan, [], ctx, every=True)
    assert not stale.allowed and stale.refused_id == "REC-2" and stale.refused_id not in stale.edited_ids
    assert stale.refusal.rule_id == "R9-amount-on-record"


async def test_an_edit_gives_a_held_away_line_a_title_built_from_the_records(world):
    plan = await hh0007_plan(world)
    edits = [Edit(recommendation_id="REC-2", field="amount", old=60_000, new=40_000)]
    check = await validate_edits(plan, edits, world.tools.policy_context(world.run()))
    edited = apply_edits(plan, edits, check, editor="advisor-1")
    assert edited.recommendations[1].title == "Discuss bringing the money held at Larkspur Securities to the bank"
    assert edited.headline == "Invest $105,000 in Balanced Growth"
