// What an approval releases, in words. With no edit, the drafts on screen are
// released as they are. With an edit, the server applies the edit, raises the
// plan version by one, writes both drafts again from the edited plan and
// releases those. The drafts that were on screen stay drafts.

import type { AuditEvent, Plan } from '../../api/types'
import { plural } from '../../lib/format'

/** The ids of a plan's drafts: the plan document, then the invitation if there is one. */
const draftsOf = (plan: Pick<Plan, 'draft_id' | 'invite_draft_id'>): string[] => [plan.draft_id, plan.invite_draft_id].filter((id): id is string => id != null)

/** The version an approval releases: the one on screen, or the next one when the plan was edited. */
export function versionToRelease(plan: Pick<Plan, 'version'>, edits: unknown[]): number {
  return edits.length > 0 ? plan.version + 1 : plan.version
}

/** The paragraph of the approve dialog that says what the approval is for and what is released. */
export function approvalIsFor(plan: Pick<Plan, 'version' | 'invite_draft_id'>, edits: unknown[]): string {
  const both = plan.invite_draft_id != null
  const refused = 'If the plan has changed since you opened it, the approval is refused and nothing is released.'
  if (edits.length === 0) return `Your approval is for version ${plan.version} and ${both ? 'these two drafts' : 'this draft'}, as shown here. ${refused}`
  const next = versionToRelease(plan, edits)
  return (
    `You reviewed version ${plan.version} and ${both ? 'these two drafts' : 'this draft'}. Because you edited the plan, ` +
    `the plan document is written again with your edits and released as version ${next}` +
    `${both ? `, with a meeting invitation draft for version ${next}` : ''}. ` +
    `The ${both ? 'two drafts' : 'draft'} named above ${both ? 'stay drafts and are' : 'stays a draft and is'} never released. ${refused}`
  )
}

export interface Released {
  /** What the approver had on screen. */
  reviewed: string
  reviewedIds: string[]
  /** What was actually released. */
  released: string
  releasedIds: string[]
  /** True when the released drafts are not the reviewed ones, because the plan was edited. */
  rewritten: boolean
}

/** What was reviewed and what was released, for the banner of a released plan. Null before a release. */
export function whatWasReleased(plan: Pick<Plan, 'status' | 'version' | 'draft_id' | 'invite_draft_id' | 'approval'>): Released | null {
  const approval = plan.approval
  if (!approval || approval.decision !== 'approved' || plan.status !== 'released') return null
  const reviewedVersion = approval.reviewed_version ?? approval.version
  const reviewedIds = approval.reviewed_draft_ids
  const releasedIds = draftsOf(plan)
  const rewritten = plan.version !== reviewedVersion || releasedIds.join('|') !== reviewedIds.join('|')
  const what = plan.invite_draft_id ? 'the plan document and the meeting invitation draft' : 'the plan document'
  return {
    reviewed: `Version ${reviewedVersion}${reviewedIds.length ? `, ${plural(reviewedIds.length, 'draft')}` : ''}`,
    reviewedIds,
    released: rewritten
      ? `Version ${plan.version}: ${what}, written again with the edits. The reviewed ${reviewedIds.length === 1 ? 'draft stays a draft' : 'drafts stay drafts'}.`
      : `Version ${plan.version}: ${what}, as reviewed.`,
    releasedIds,
    rewritten,
  }
}

/** Where the decision is in a plan's audit events, oldest first: the row to bring into view. -1 if none. */
export function decisionIndex(events: Pick<AuditEvent, 'kind'>[]): number {
  return events.findLastIndex((e) => e.kind === 'approval.recorded')
}

/**
 * Why a sentence is under "Removed after the edit". The advisor read it, and
 * the evidence check passed it. It left the plan because it described the
 * proposal as it was before the advisor's own edit.
 */
export function removedAfterEdit(n: number, editor: string | undefined): string {
  const one = n === 1
  return (
    `${editor ?? 'The advisor'} edited the recommendation ${one ? 'this sentence was' : 'these sentences were'} written for. ` +
    `${one ? 'It describes' : 'They describe'} the proposal as it was before the edit, so ${one ? 'it is' : 'they are'} not in the released plan. ` +
    `The evidence check did not drop ${one ? 'it' : 'them'}.`
  )
}
