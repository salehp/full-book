import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter, Route, Routes } from 'react-router'
import { beforeEach, describe, expect, it } from 'vitest'
import { setCurrentUserId } from '../../api/session'
import type { PlanDetail } from '../../api/types'
import { mockApi, resetMock } from '../../mock/server'
import { AskProvider } from '../ask/AskContext'
import { approveRequest } from './model'
import { PlanPage } from './PlanPage'
import { approvalIsFor, decisionIndex, removedAfterEdit, versionToRelease, whatWasReleased } from './release'

beforeEach(() => {
  resetMock()
  setCurrentUserId('advisor-1')
})

/** The plan screen as it is drawn for this plan, with the answers already loaded. */
function screen(detail: PlanDetail): string {
  const client = new QueryClient()
  client.setQueryData(['plan', detail.plan.plan_id], detail)
  const page = createElement(Routes, null, createElement(Route, { path: '/plans/:planId', element: createElement(PlanPage) }))
  const routed = createElement(MemoryRouter, { initialEntries: [`/plans/${detail.plan.plan_id}`] }, page)
  return renderToStaticMarkup(createElement(QueryClientProvider, { client }, createElement(AskProvider, null, routed)))
}

/** A plan approved after the advisor edited it, as the backend returns it: version 2, new drafts, one sentence removed. */
async function approvedAfterAnEdit(): Promise<PlanDetail> {
  const { plan } = await mockApi.plan('PLAN-0007-1')
  const detail = await mockApi.approve('PLAN-0007-1', approveRequest(plan, [], '', 95, []))
  const invest = detail.plan.recommendations[0]!
  const sentence = invest.rationale.at(-1)!
  return {
    ...detail,
    plan: {
      ...detail.plan,
      version: 2,
      draft_id: 'DRF-EDITED-PLAN',
      invite_draft_id: 'DRF-EDITED-INVITE',
      recommendations: [{ ...invest, rationale: invest.rationale.slice(0, -1), edited_by: 'advisor-1' }, ...detail.plan.recommendations.slice(1)],
      removed_after_edit: [{ statement: sentence, reason: "written for the proposal before the advisor's edit" }],
      approval: { ...detail.plan.approval!, version: 2, edits: [{ recommendation_id: invest.recommendation_id, field: 'amount', old: 105000, new: 100000 }] },
    },
  }
}

describe('what an approval releases', () => {
  it('releases the drafts on screen when nothing was edited', () => {
    const plan = { version: 1, invite_draft_id: 'DRF-2' }
    expect(versionToRelease(plan, [])).toBe(1)
    expect(approvalIsFor(plan, [])).toBe(
      'Your approval is for version 1 and these two drafts, as shown here. If the plan has changed since you opened it, the approval is refused and nothing is released.',
    )
    expect(approvalIsFor({ version: 1, invite_draft_id: null }, [])).toContain('version 1 and this draft, as shown here')
  })

  it('says the plan document is written again with the edits and released as the new version', () => {
    const plan = { version: 1, invite_draft_id: 'DRF-2' }
    const edits = [{ recommendation_id: 'REC-1', field: 'amount', old: 235000, new: 200000 }]
    expect(versionToRelease(plan, edits)).toBe(2)
    const text = approvalIsFor(plan, edits)
    expect(text).toContain('Because you edited the plan, the plan document is written again with your edits and released as version 2, with a meeting invitation draft for version 2.')
    expect(text).toContain('The two drafts named above stay drafts and are never released.')
    expect(text).not.toContain('as shown here')
    expect(approvalIsFor({ version: 3, invite_draft_id: null }, edits)).toContain('released as version 4. The draft named above stays a draft and is never released.')
  })

  it('names what was reviewed and what was actually released', async () => {
    const { plan } = await mockApi.plan('PLAN-0007-1')
    expect(whatWasReleased(plan)).toBeNull() // nothing is released yet
    const asReviewed = (await mockApi.approve('PLAN-0007-1', approveRequest(plan, [], '', 95, []))).plan
    expect(whatWasReleased(asReviewed)).toMatchObject({
      reviewed: 'Version 1, 2 drafts',
      released: 'Version 1: the plan document and the meeting invitation draft, as reviewed.',
      releasedIds: [plan.draft_id, plan.invite_draft_id],
      rewritten: false,
    })
    resetMock()
    const edited = (await approvedAfterAnEdit()).plan
    expect(whatWasReleased(edited)).toMatchObject({
      reviewed: 'Version 1, 2 drafts',
      reviewedIds: [plan.draft_id, plan.invite_draft_id],
      released: 'Version 2: the plan document and the meeting invitation draft, written again with the edits. The reviewed drafts stay drafts.',
      releasedIds: ['DRF-EDITED-PLAN', 'DRF-EDITED-INVITE'],
      rewritten: true,
    })
  })

  it('finds the decision among the events of a plan, however many came before it', () => {
    const before = Array.from({ length: 150 }, () => ({ kind: 'tool.called' }))
    const events = [...before, { kind: 'approval.recorded' }, { kind: 'draft.released' }, { kind: 'draft.released' }, { kind: 'run.completed' }]
    expect(decisionIndex(events)).toBe(150)
    expect(decisionIndex(before)).toBe(-1)
  })

  it('explains a sentence removed after an edit without blaming the evidence check', () => {
    expect(removedAfterEdit(1, 'Maya Okafor')).toBe(
      'Maya Okafor edited the recommendation this sentence was written for. It describes the proposal as it was before the edit, so it is not in the released plan. The evidence check did not drop it.',
    )
    expect(removedAfterEdit(2, undefined)).toContain('The advisor edited the recommendation these sentences were written for.')
  })
})

describe('the plan screen', () => {
  it('shows a statement the evidence check dropped under the evidence check, as before', async () => {
    const html = screen(await mockApi.plan('PLAN-0042-1'))
    expect(html).toContain('The evidence check dropped 1 statement from this plan.')
    expect(html).toContain('Dropped by the evidence check')
    expect(html).toContain('Dropped by a check in code.')
    expect(html).not.toContain('Removed after the edit')
  })

  it('shows a sentence removed after an edit under its own heading, with no evidence-check banner', async () => {
    const detail = await approvedAfterAnEdit()
    const html = screen(detail)
    expect(html).toContain('Removed after the edit')
    expect(html).toContain('The evidence check did not drop it.')
    expect(html).toContain(detail.plan.removed_after_edit[0]!.statement.text.slice(0, 30))
    expect(html).not.toContain('The evidence check dropped')
    expect(html).not.toContain('Dropped by the evidence check')
    expect(html).not.toContain('goes to full review')
    // The banner names what was released, and both released drafts can be read.
    expect(html).toContain('What was reviewed')
    expect(html).toContain('What was released')
    expect(html).toContain('Version 2: the plan document and the meeting invitation draft, written again with the edits.')
    expect(html).toContain('DRF-EDITED-PLAN, DRF-EDITED-INVITE')
    expect(html).toContain('Read the released plan document')
    expect(html).toContain('Read the released meeting invitation draft')
    expect(html).toContain('See the approval in the audit trail')
  })

  it('has nothing under either heading for a plan that was approved as drafted', async () => {
    const { plan } = await mockApi.plan('PLAN-0007-1')
    const html = screen(await mockApi.approve('PLAN-0007-1', approveRequest(plan, [], '', 95, [])))
    expect(html).not.toContain('Removed after the edit')
    expect(html).not.toContain('The evidence check dropped')
    expect(html).toContain('Version 1: the plan document and the meeting invitation draft, as reviewed.')
    // The sentence that allowed the approval names the person and the role, not a user id.
    expect(html).toContain('so Maya Okafor, advisor, may approve it.')
    expect(html).not.toContain('advisor-1 (advisor)')
  })
})
