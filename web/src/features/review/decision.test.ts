import { QueryClient, QueryClientProvider } from '@tanstack/react-query'
import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { describe, expect, it } from 'vitest'
import type { Edit, Plan } from '../../api/types'
import { mockApi } from '../../mock/server'
import { ApproveDialog, DocumentDialog, REJECT_MEANS, RejectDialog } from './Decision'

const nothing = () => {}
const within = (element: ReturnType<typeof createElement>, client = new QueryClient()) => renderToStaticMarkup(createElement(QueryClientProvider, { client }, element))

function dialog(plan: Plan, edits: Edit[] = []): string {
  const props = { open: true, onClose: nothing, plan, edits, flags: [], opened: new Set<string>(), openedRefs: [], checksSeen: true, startedAt: 0, onShowFlag: nothing, onShowChecks: nothing }
  return within(createElement(ApproveDialog, props))
}

describe('the approval note', () => {
  it('can be typed for a plan shown in the fast lane, because the lane is worked out again at approval', async () => {
    const { plan } = await mockApi.plan('PLAN-0007-1')
    expect(plan.lane).toBe('fast')
    const html = dialog(plan)
    // A customer flagged as vulnerable while the plan waited makes this a full-review plan at approval.
    // The supervisor must be able to give the note the server then asks for.
    expect(html).toContain('Approval note, if one is asked for')
    expect(html).toContain('<textarea')
    expect(html).not.toContain('Add an approval note.') // it is not asked for up front
  })

  it('is required up front for a plan stored in full review', async () => {
    const { plan } = await mockApi.plan('PLAN-0031-1')
    expect(plan.lane).toBe('full_review')
    const html = dialog(plan)
    expect(html).toContain('Add an approval note.')
    expect(html).not.toContain('if one is asked for')
  })
})

describe('what the approve dialog says will be released', () => {
  it('offers both drafts to read, and says the approval is for the drafts on screen', async () => {
    const { plan } = await mockApi.plan('PLAN-0007-1')
    const html = dialog(plan)
    expect(html).toContain('Read the plan document as drafted')
    expect(html).toContain('Read the meeting invitation draft')
    expect(html).toContain('Your approval is for version 1 and these two drafts, as shown here.')
    expect(html).not.toContain('written again')
  })

  it('says the plan document is written again with the edits and released as the new version', async () => {
    const { plan } = await mockApi.plan('PLAN-0007-1')
    const rec = plan.recommendations[0]!
    const html = dialog(plan, [{ recommendation_id: rec.recommendation_id, field: 'amount', old: rec.amount, new: 100000 }])
    expect(html).toContain('the plan document is written again with your edits and released as version 2')
    expect(html).toContain('The two drafts named above stay drafts and are never released.')
    expect(html).not.toContain('as shown here')
  })

  it('offers no invitation to read for a plan that has none', async () => {
    const { plan } = await mockApi.plan('PLAN-0023-1') // the customer opted out of contact
    expect(plan.invite_draft_id).toBeNull()
    expect(dialog(plan)).not.toContain('Read the meeting invitation draft')
  })
})

describe('the meeting invitation draft', () => {
  it('opens from the plan as the plan document does', async () => {
    const { plan } = await mockApi.plan('PLAN-0007-1')
    const invitation = await mockApi.planDraft('PLAN-0007-1', 'meeting_invite')
    expect(invitation).toMatchObject({ kind: 'meeting_invite', draft_id: plan.invite_draft_id, status: 'draft' })
    const client = new QueryClient()
    client.setQueryData(['plan-draft', plan.plan_id, 'meeting_invite'], invitation)
    const html = within(createElement(DocumentDialog, { open: true, onClose: nothing, plan, kind: 'meeting_invite' }), client)
    expect(html).toContain('Meeting invitation draft')
    expect(html).toContain(`Draft, not released · version 1 · ${plan.invite_draft_id}`)
    expect(html).toContain(invitation.body_markdown.split('\n')[0])
  })
})

describe('the reject dialog', () => {
  it('says what happens: the plan stays in the queue, marked Rejected', async () => {
    const { plan } = await mockApi.plan('PLAN-0031-1')
    const html = within(createElement(RejectDialog, { open: true, onClose: nothing, plan, startedAt: 0 }))
    expect(html).toContain(REJECT_MEANS)
    expect(REJECT_MEANS).toContain('The plan stays in the queue, marked Rejected.')
    expect(html).not.toContain('leaves the queue')
    // And that is what happens.
    await mockApi.reject('PLAN-0031-1', { reason: 'The customer is moving abroad.', review_seconds: 30 })
    const row = (await mockApi.queue()).find((item) => item.plan_id === 'PLAN-0031-1')
    expect(row).toMatchObject({ status: 'rejected', lane: 'full_review' })
  })
})
