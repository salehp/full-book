"""The release node: what happens when a person decides.

On approval it runs every check an approval must pass, in one ordered function
(`_approve`), and saves nothing until all pass. Then it records the approval,
mints the token from the stored approval and releases the drafts.

`release` is written so that it can run more than once for one decision and
still leave one approval, one release of each draft and one set of audit rows.
"""

from __future__ import annotations

from fullbook.domain.gateway_types import Draft, Profile
from fullbook.domain.models import (
    Approval,
    Decision,
    Edit,
    EditValidationResponse,
    Lane,
    Plan,
    PlanStatus,
    RuleResult,
    User,
)
from fullbook.domain.runtime import RunContext
from fullbook.governance.approvals import (
    EditCheck,
    EditError,
    apply_edits,
    approval_id_for,
    binding_problem,
    issue_approval_token,
    plan_draft_ids,
    validate_edits,
)
from fullbook.governance.evidence import drop_statements
from fullbook.governance.lane import VULNERABLE
from fullbook.governance.policy import (
    R5,
    ApprovalTokenParameters,
    ApprovePlan,
    CreateMeetingInvite,
    customer_is_vulnerable,
    decide,
)
from fullbook.tools.scopes import RELEASE

from ..book import latest_plan
from ..runtime import Runtime, now
from ..tools import POLICY
from .state import WAITING, AdvisorDecision, PlanRunError, PlanState, StillWaiting, lane_for, run_context
from .steps import Steps

# In the full-review lane an approval must say why, in at least this many characters.
FULL_REVIEW_NOTE_MIN = 8

EDITED_REASON = "written for the proposal before the advisor's edit"
RECORDS_CHANGED = "The customer's records have changed since this plan was prepared."
EDIT_KEEPS_FULL_REVIEW = (
    "The plan was in full review before the edits. An edit does not move a plan out of full review."
)
EDITS_NEED_FULL_REVIEW = "With these edits the plan needs a full review."
RECORDS_NEED_FULL_REVIEW = f"{RECORDS_CHANGED} The plan now needs a full review."


class ReleaseNode(Steps):
    # ---- 7. release --------------------------------------------------------

    async def release(self, state: PlanState) -> PlanState:
        decision = AdvisorDecision.model_validate(state["decision"])
        # From here on this is a person's action. Every audit row names that person.
        # A release that stopped half way carries on with the same decision, so the same person.
        run = run_context(state, user_id=decision.user.user_id)
        plan = await self._plan(state)

        # Stage 1: record the decision on the plan. Skipped if an earlier pass did it.
        if plan.status in WAITING:
            allowed: Decision | None = None
            if decision.decision == "approved":
                result = await self._approve(run, state, plan, decision)
                if isinstance(result, StillWaiting):
                    return result.state()
                plan, allowed = result
            approval = Approval(
                approval_id=approval_id_for(plan.plan_id),
                plan_id=plan.plan_id,
                version=plan.version,
                approver=decision.user,
                decision=decision.decision,
                reason=decision.reason,
                review_seconds=decision.review_seconds,
                edits=decision.edits if decision.decision == "approved" else [],
                reviewed_version=decision.plan_version,
                reviewed_draft_ids=list(decision.draft_ids or []),
                rule_results=allowed.results if allowed else [],
                rulebook_version=allowed.rulebook_version if allowed else None,
                created_at=now(),
            )
            status = PlanStatus.approved if decision.decision == "approved" else PlanStatus.rejected
            plan = await self._save(plan.model_copy(update={"status": status, "approval": approval}))

        # Stage 2: the approval record and its audit row. Each exists at most once.
        approval = plan.approval
        if approval is None:
            raise PlanRunError(f"Plan {plan.plan_id} is {plan.status.value} but has no decision on it.")
        await self.rt.stores.approvals.record(approval)
        allowed_by = next((r for r in approval.rule_results), None)
        await self._once(
            "approval.recorded",
            run,
            f"user:{approval.approver.user_id}",
            {
                "decision": approval.decision,
                "approval_id": approval.approval_id,
                "approver_id": approval.approver.user_id,
                "approver_name": approval.approver.name,
                "approver_role": approval.approver.role,
                "version": approval.version,
                "reviewed_version": approval.reviewed_version,
                "reviewed_draft_ids": approval.reviewed_draft_ids,
                "lane": plan.lane.value,
                "review_seconds": approval.review_seconds,
                "edits": len(approval.edits),
                # Sentences written for the proposal as it was before an edit. The evidence
                # check did not drop them, so they are recorded here and not as dropped statements.
                "removed_after_edit": [
                    {
                        "reason": item.reason,
                        "text": item.statement.text,
                        "statement_id": item.statement.statement_id,
                        "section": item.statement.section,
                    }
                    for item in plan.removed_after_edit
                ],
                "reason": approval.reason,
                "opened_refs": len(decision.opened_refs),
                "rule_id": allowed_by.rule_id if allowed_by else None,
                "rule_version": allowed_by.rule_version if allowed_by else None,
                "rulebook_version": approval.rulebook_version,
            },
        )

        # Stage 3: release the drafts, with a token minted from the stored approval.
        if approval.decision == "approved" and plan.status != PlanStatus.released:
            await self._once("step.started", run, RELEASE, {"step": "release"}, key="step")
            plan = await self._release_drafts(run, state, plan, approval)

        # Stage 4: close the run.
        info = await self.rt.stores.runs.get(run.run_id)
        if info is not None and info.status != "completed":
            await self.rt.stores.runs.save(info.model_copy(update={"status": "completed", "finished_at": now()}))
        await self._once("run.completed", run, RELEASE, {"plan_status": plan.status.value})
        return {"outcome": plan.status.value, "refusal": None, "error": None}

    async def _approve(
        self, run: RunContext, state: PlanState, plan: Plan, decision: AdvisorDecision
    ) -> StillWaiting | tuple[Plan, Decision]:
        """Every check an approval must pass, in order. Nothing is saved or released here.

        Returns the plan as it will be released (with the edits applied) and the
        policy decision that let this person approve it, or why the plan is
        still waiting. The order matters: the lane is worked out again, on the
        plan after the edits and from the records as they are now, before the
        approver rule is judged. So neither an edit nor a record that changed
        while the plan waited can get round it.
        """
        rt, user = self.rt, decision.user

        # 1. Can this plan be approved at all?
        blocked = await why_not_approvable(rt, plan)
        if blocked:
            return StillWaiting("blocked", blocked)

        # 2. Is the approval for the plan as it is stored, the one that was on screen?
        stale = binding_problem(plan, decision.plan_version, decision.draft_ids)
        if stale:
            await write_approval_denied(rt, run, user, "stale", stale)
            return StillWaiting("stale", stale)

        # 3. The policy, again, on every recommendation, with the edits applied.
        #    It reads the customer's records now. They may have changed while the plan waited.
        ctx = rt.tools.policy_context(run)
        try:
            check = await validate_edits(plan, decision.edits, ctx, every=True)
        except EditError as exc:
            return StillWaiting("edits_invalid", str(exc))
        if not check.allowed:
            if check.refused_id in check.edited_ids:
                await write_edit_denied(rt, run, user, decision.edits, check)
                return StillWaiting("edits_refused", refusal=check.response)
            denial = check.refusal
            assert denial is not None
            message = f"{RECORDS_CHANGED} {denial.message} Prepare a new plan for this household."
            await write_approval_denied(rt, run, user, "records_changed", message, denial, check.rulebook_version)
            return StillWaiting("records_changed", message, check.response)

        # 4. May the customer still be contacted? The invitation was drafted when the plan was prepared.
        if plan.invite_draft_id:
            outreach = await decide(CreateMeetingInvite(household_id=plan.household_id), ctx)
            if not outreach.allowed:
                denial = outreach.denials[0]
                message = f"{RECORDS_CHANGED} {denial.message} Prepare a new plan for this household."
                await write_approval_denied(
                    rt, run, user, "records_changed", message, denial, outreach.rulebook_version
                )
                refusal = EditValidationResponse(allowed=False, results=outreach.results)
                return StillWaiting("records_changed", message, refusal)

        # 5. Apply the edits in memory and work out the lane again, edits or no edits.
        #    The vulnerable flag is read now, through the same context as the rules above.
        vulnerable = await customer_is_vulnerable(plan.household_id, ctx)
        edited = self._with_edits(state, plan, decision, check, vulnerable)

        # 6. Rule R8: who may approve a plan in this lane. Judged on the lane just worked out.
        allowed = await decide(
            ApprovePlan(
                plan_id=plan.plan_id,
                lane=edited.lane,
                approver_id=user.user_id,
                approver_role=user.role,
                approver_name=user.name,
            ),
            ctx,
        )
        if not allowed.allowed:
            denial = allowed.denials[0]
            message = denial.message
            if edited.lane != plan.lane:
                message = f"{why_full_review_now(plan, edited, decision.edits)} {message}"
            await write_approval_denied(rt, run, user, "forbidden", message, denial, allowed.rulebook_version)
            return StillWaiting("forbidden", message, EditValidationResponse(allowed=False, results=allowed.results))

        # 7. Full review needs a note from the approver. Checked in code, not only on screen.
        if edited.lane == Lane.full_review and len((decision.reason or "").strip()) < FULL_REVIEW_NOTE_MIN:
            return StillWaiting("blocked", "A plan in full review needs an approval note of a few words.")

        # 8. Only now, with the approval allowed, ask the planning engine for the chart of an edited amount.
        return await self._with_projection(run, edited), allowed

    def _with_edits(
        self, state: PlanState, plan: Plan, decision: AdvisorDecision, check: EditCheck, vulnerable: bool
    ) -> Plan:
        """The plan with the allowed edits applied, what the edit made untrue removed, and the lane worked out again.

        Nothing is saved. `check` holds the policy's decision on every line, made
        from the records as they are now, and `vulnerable` is the flag read now.
        The lane is worked out from those whether or not there are edits. With
        no edits and no change of lane, the plan is returned as it is stored.
        """
        edited = plan
        if decision.edits:
            before = {r.recommendation_id: r for r in plan.recommendations}
            edited = apply_edits(plan, decision.edits, check, editor=decision.user.user_id)
            after = {r.recommendation_id: r for r in edited.recommendations}

            stale: dict[str, str] = {}
            for recommendation_id, old in before.items():
                new = after.get(recommendation_id)
                if new is None or (new.amount, new.portfolio_id) == (old.amount, old.portfolio_id):
                    continue
                # A sentence about the projection, or about a portfolio that was
                # swapped out, described the old proposal. It does not go out.
                for statement in new.rationale:
                    about_old_portfolio = (
                        new.portfolio_id != old.portfolio_id
                        and f"products:portfolio:{old.portfolio_id}" in statement.refs
                    )
                    if about_old_portfolio or any(ref.startswith("planning:") for ref in statement.refs):
                        stale[statement.statement_id] = EDITED_REASON
            edited, removed = drop_statements(edited, stale)
            # They leave the plan because of the edit, not because the evidence check
            # failed them. So they are kept apart from the statements that check dropped.
            edited = edited.model_copy(
                update={
                    "dropped_statements": plan.dropped_statements,
                    "removed_after_edit": plan.removed_after_edit + removed,
                }
            )

        # The lane comes from the rule results stored on the plan, the rule results
        # of the policy run just made on every line, the checker's result and the
        # vulnerable flag as it is now. An approval can move a plan into full
        # review. It cannot move one out: the person approving may not lower their
        # own bar, and a plan that needed a full review when it was prepared still does.
        lane = lane_for(edited, state, *check.decisions.values(), vulnerable=vulnerable)
        if plan.lane == Lane.full_review and lane.lane != Lane.full_review:
            if not decision.edits:
                return plan
            return edited.model_copy(
                update={"lane": Lane.full_review, "lane_reasons": [*plan.lane_reasons, EDIT_KEEPS_FULL_REVIEW]}
            )
        if not decision.edits and lane.lane == plan.lane:
            return plan
        return edited.model_copy(update={"lane": lane.lane, "lane_reasons": lane.reasons})

    async def _with_projection(self, run: RunContext, plan: Plan) -> Plan:
        """The chart must be for the amount that is released, so an edited amount gets a new projection."""
        invest = next((r for r in plan.recommendations if r.kind == "invest_cash"), None)
        if invest is None:
            return plan.model_copy(update={"projection": None}) if plan.projection else plan
        if invest.edited_by:
            return plan.model_copy(update={"projection": await self._project(run, invest)})
        return plan

    async def _release_drafts(self, run: RunContext, state: PlanState, plan: Plan, approval: Approval) -> Plan:
        if approval.edits:
            # The approved version is not the drafted one. Draft the approved
            # version; the earlier drafts stay as drafts and are never released.
            profile = Profile.model_validate(state["brief"]["profile"])
            plan = await self._save(await self._create_drafts(run, plan, profile))
        draft_ids = plan_draft_ids(plan)
        # The token comes from the governance function, which reads the stored
        # approval itself. There is no other way to mint one.
        rules = self.rt.tools.policy_context(run).rules
        token = await issue_approval_token(
            self.rt.stores.approvals,
            plan_id=plan.plan_id,
            version=plan.version,
            draft_ids=draft_ids,
            key=self.rt.settings.approval_signing_key.get_secret_value(),
            lifetime_seconds=rules.parameters(R5, ApprovalTokenParameters).token_lifetime_seconds,
        )
        events = await self.rt.stores.audit.for_run(run.run_id)
        already = {e.payload.get("draft_id") for e in events if e.kind == "draft.released"}
        for draft_id in draft_ids:
            if draft_id in already:
                continue
            # The executor checks the token (rule R5), and the drafts gateway checks it again.
            envelope = await self.release_code.call(
                "drafts.release_draft", {"draft_id": draft_id, "approval_token": token}, run
            )
            released = Draft.model_validate(envelope.data)
            await self.rt.audit.write(
                "draft.released",
                run,
                RELEASE,
                {
                    "kind": released.kind,
                    "draft_id": released.draft_id,
                    "version": released.version,
                    "released_by": released.released_by,
                },
            )
        return await self._save(plan.model_copy(update={"status": PlanStatus.released}))


async def why_not_approvable(runtime: Runtime, plan: Plan) -> str | None:
    """A sentence when this waiting plan may not be approved at all, or None when it may.

    Checked inside the release node, so it holds however the graph is resumed.
    Who may approve (rule R8) and the note for full review are checked later,
    on the plan after the edits.
    """
    if plan.status == PlanStatus.needs_data:
        return "This plan is a request for updated details. Nothing in it can be approved for release."
    if plan.status == PlanStatus.held:
        return "This plan is held because the customer opted out of contact. It cannot be approved for release."
    newest = await latest_plan(runtime.stores, plan.household_id)
    if newest is not None and newest.plan_id != plan.plan_id:
        return f"A newer plan, {newest.plan_id}, exists for this household. Review that one."
    return None


def why_full_review_now(plan: Plan, as_approved: Plan, edits: list[Edit]) -> str:
    """One or two sentences on why a plan that was not in full review is in it at approval.

    It is the edits, unless there are none or the customer has been flagged as
    vulnerable since. Then it is the records, and the new reasons are given.
    """
    new = [reason for reason in as_approved.lane_reasons if reason not in plan.lane_reasons]
    if edits and VULNERABLE not in new:
        return EDITS_NEED_FULL_REVIEW
    return " ".join([RECORDS_NEED_FULL_REVIEW, *new])


async def write_edit_denied(runtime: Runtime, run: RunContext, user: User, edits: list[Edit], check: EditCheck) -> None:
    """The `edit.denied` event, for the validate endpoint and for a refusal at approval."""
    denial = check.refusal
    assert denial is not None, "write_edit_denied is only called for a refused check"
    await runtime.audit.write(
        "edit.denied",
        run,
        POLICY,
        {
            "rule_id": denial.rule_id,
            "message": denial.message,
            "max_allowed": denial.max_allowed,
            "rulebook_version": check.rulebook_version,
            "user_id": user.user_id,
            "user_name": user.name,
            "edits": [e.model_dump(mode="json") for e in edits],
            "result": denial.model_dump(mode="json"),
        },
    )


async def write_approval_denied(
    runtime: Runtime,
    run: RunContext,
    user: User,
    reason: str,
    message: str,
    denial: RuleResult | None = None,
    rulebook_version: str | None = None,
) -> None:
    """The `approval.denied` event: a person tried to approve and was refused.

    `reason` is "stale", "records_changed" or "forbidden". When a policy rule
    refused, the row carries the rule, its version and the rule book version.
    """
    await runtime.audit.write(
        "approval.denied",
        run,
        POLICY,
        {
            "reason": reason,
            "rule_id": denial.rule_id if denial else None,
            "rule_version": denial.rule_version if denial else None,
            "rulebook_version": rulebook_version,
            "message": message,
            "user_id": user.user_id,
            "user_name": user.name,
            "user_role": user.role,
            "result": denial.model_dump(mode="json") if denial else None,
        },
    )
