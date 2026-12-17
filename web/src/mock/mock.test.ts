// The mock must tell the story in docs/architecture/contracts.md section 3.
// If these fail, the screens in mock mode no longer match the real system.

import { beforeEach, describe, expect, it } from 'vitest'
import { ApiError } from '../api/errors'
import { setCurrentUserId } from '../api/session'
import type { ApproveRequest, Plan } from '../api/types'
import { approveRequest, approver } from '../features/review/model'
import { droppedSentences, LATER_DROPPED, NOT_YET_CHECKED, uncheckedTags } from '../lib/events'
import { EVENT_KINDS, RULE_IDS, TOOL_NAMES } from '../lib/labels'
import { HOUSEHOLDS } from './book'
import { mockApi, resetMock } from './server'

const NOTE = 'Reviewed the size with the customer file.'

/** The approve request for the plan as it is on screen, as the review screen builds it. */
function shown(plan: Plan, more: Partial<ApproveRequest> = {}): ApproveRequest {
  return { ...approveRequest(plan, [], '', 60, []), ...more }
}

async function refusal(promise: Promise<unknown>): Promise<ApiError> {
  const error = await promise.then(
    () => null,
    (e: unknown) => e,
  )
  expect(error).toBeInstanceOf(ApiError)
  return error as ApiError
}

beforeEach(() => {
  resetMock()
  setCurrentUserId('advisor-1')
})

describe('the generated book', () => {
  it('has 60 households, 40 of them with no advisor', () => {
    expect(HOUSEHOLDS).toHaveLength(60)
    expect(HOUSEHOLDS.filter((h) => !h.spec.covered)).toHaveLength(40)
  })

  it('gives every planned household a higher score than every unplanned one', async () => {
    const queue = await mockApi.queue()
    const planned = new Set(queue.map((q) => q.household_id))
    const lowestPlanned = Math.min(...queue.map((q) => q.score))
    const others = HOUSEHOLDS.filter((h) => !h.spec.covered && !planned.has(h.id))
    expect(Math.max(...others.map((h) => h.score.score))).toBeLessThan(lowestPlanned)
  })
})

describe('the overnight queue', () => {
  it('holds 12 plans in the lanes the contract fixes', async () => {
    const queue = await mockApi.queue()
    const lane = (id: string) => queue.find((q) => q.household_id === id)?.lane
    expect(queue).toHaveLength(12)
    expect(queue[0]?.household_id).toBe('HH-0007')
    expect(lane('HH-0007')).toBe('fast')
    expect(lane('HH-0019')).toBe('data_request')
    expect(lane('HH-0023')).toBe('hold')
    expect(lane('HH-0031')).toBe('full_review')
    expect(lane('HH-0042')).toBe('full_review')
    expect(lane('HH-0055')).toBeUndefined()
  })

  it('shows HH-0007 refused at $180,000 and accepted at $105,000', async () => {
    const { plan, evidence } = await mockApi.plan('PLAN-0007-1')
    const rec = plan.recommendations[0]!
    expect(rec.amount).toBe(105000)
    expect(rec.denied_attempts).toHaveLength(1)
    expect(rec.denied_attempts[0]).toMatchObject({ rule_id: 'R3-cash-floor', outcome: 'deny', max_allowed: 107200 })
    expect(rec.denied_attempts[0]?.facts).toMatchObject({ amount: 180000, cash_after: 34000, cash_floor: 106800 })
    // Every ref a kept statement cites can be resolved.
    const cited = [...plan.summary, ...plan.findings, ...plan.open_questions, ...plan.recommendations.flatMap((r) => r.rationale)].flatMap((s) => s.refs)
    expect(cited.length).toBeGreaterThan(10)
    expect(cited.filter((ref) => !evidence[ref])).toEqual([])
  })

  it('refuses HH-0031 twice, for suitability and then the cash floor', async () => {
    const { plan } = await mockApi.plan('PLAN-0031-1')
    expect(plan.recommendations[0]?.denied_attempts.map((d) => d.rule_id)).toEqual(['R2-shelf-and-suitability', 'R3-cash-floor'])
    expect(plan.recommendations[0]?.portfolio_id).toBe('MP-CON')
  })

  it('drafts no meeting invitation for the household that opted out', async () => {
    const { plan } = await mockApi.plan('PLAN-0023-1')
    expect(plan.status).toBe('held')
    expect(plan.invite_draft_id).toBeNull()
  })
})

describe('edits and approval', () => {
  it('refuses raising HH-0007 to $150,000 and says the most allowed is $107,200', async () => {
    const { plan } = await mockApi.plan('PLAN-0007-1')
    const rec = plan.recommendations[0]!
    const edit = { recommendation_id: rec.recommendation_id, field: 'amount' as const, old: 105000, new: 150000 }
    const response = await mockApi.validateEdits('PLAN-0007-1', { edits: [edit] })
    expect(response.allowed).toBe(false)
    const denial = response.results.find((r) => r.outcome === 'deny')
    expect(denial).toMatchObject({ rule_id: 'R3-cash-floor', max_allowed: 107200 })
    const refused = await refusal(mockApi.approve('PLAN-0007-1', shown(plan, { edits: [edit] })))
    expect(refused.status).toBe(409)
    expect((await mockApi.plan('PLAN-0007-1')).plan.status).toBe('ready')
  })

  it('releases both drafts on approval and writes the audit rows once', async () => {
    const { plan } = await mockApi.plan('PLAN-0003-1')
    const before = (await mockApi.planAudit('PLAN-0003-1')).length
    const approved = await mockApi.approve('PLAN-0003-1', shown(plan, { review_seconds: 95 }))
    expect(approved.plan.status).toBe('released')
    expect(approved.plan.approval?.approver.name).toBe('Maya Okafor')
    // The approval records what was reviewed and the rule that let this person approve.
    expect(approved.plan.approval).toMatchObject({ reviewed_version: 1, reviewed_draft_ids: [plan.draft_id, plan.invite_draft_id] })
    expect(approved.plan.approval?.rule_results.map((r) => [r.rule_id, r.outcome])).toEqual([['R8-full-review-approver', 'allow']])
    const after = await mockApi.planAudit('PLAN-0003-1')
    expect(after.slice(before).map((e) => e.kind)).toEqual(['approval.recorded', 'draft.released', 'draft.released', 'run.completed'])
    expect(after.slice(before).every((e) => e.user_id === 'advisor-1')).toBe(true)
    expect((await mockApi.planDraft('PLAN-0003-1')).status).toBe('released')
  })

  it('sends the plan version and the draft ids with every approval', async () => {
    const { plan } = await mockApi.plan('PLAN-0007-1')
    const body = approveRequest(plan, [], '  ', 12, ['banking:totals:HH-0007:liquid_cash'])
    expect(body).toEqual({ plan_version: 1, draft_ids: [plan.draft_id, plan.invite_draft_id], reason: null, edits: [], review_seconds: 12, opened_refs: ['banking:totals:HH-0007:liquid_cash'] })
    // A plan with no invitation names one draft, with no empty entry.
    const held = (await mockApi.plan('PLAN-0023-1')).plan
    expect(approveRequest(held, [], '', 0, []).draft_ids).toEqual([held.draft_id])
  })

  it('refuses an approval for a version or drafts that were not on screen', async () => {
    const { plan } = await mockApi.plan('PLAN-0007-1')
    const wrongVersion = await refusal(mockApi.approve('PLAN-0007-1', shown(plan, { plan_version: 3 })))
    expect(wrongVersion.status).toBe(409)
    expect(wrongVersion.message).toContain('Open it again before approving')
    const wrongDrafts = await refusal(mockApi.approve('PLAN-0007-1', shown(plan, { draft_ids: ['DRF-OTHER'] })))
    expect(wrongDrafts.status).toBe(409)
    expect((await mockApi.plan('PLAN-0007-1')).plan.status).toBe('ready')
    const kinds = (await mockApi.planAudit('PLAN-0007-1')).map((e) => e.kind)
    expect(kinds.filter((k) => k === 'approval.denied')).toHaveLength(2)
    expect(kinds).not.toContain('draft.released')
  })
})

describe('a second run and the counts', () => {
  it('makes a new plan at its own version 1, and keeps the earlier plan reachable from the household', async () => {
    const first = (await mockApi.plan('PLAN-0003-1')).plan
    await mockApi.approve('PLAN-0003-1', shown(first, { review_seconds: 95 }))
    const run = await mockApi.startRun('HH-0003')
    expect(run.plan_id).toBe('PLAN-0003-2')
    expect((await mockApi.plan('PLAN-0003-2')).plan.version).toBe(1)
    const view = await mockApi.household('HH-0003')
    expect(view.plan_id).toBe('PLAN-0003-2')
    expect(view.plans.map((p) => [p.plan_id, p.status, p.version])).toEqual([
      ['PLAN-0003-2', (await mockApi.plan('PLAN-0003-2')).plan.status, 1],
      ['PLAN-0003-1', 'released', 1],
    ])
    expect(view.plans[1]?.decided_at).toBeTruthy()
    expect((await mockApi.plan('PLAN-0003-1')).plan.approval?.decision).toBe('approved')
  })

  it('counts the tiles from the rows of the queue, and says which plan a person started', async () => {
    const first = (await mockApi.plan('PLAN-0003-1')).plan
    await mockApi.approve('PLAN-0003-1', shown(first, { review_seconds: 95 }))
    const approvedRows = async () => (await mockApi.queue()).filter((i) => i.status === 'released' || i.status === 'approved').length
    expect((await mockApi.metrics()).approved).toBe(1)
    expect(await approvedRows()).toBe(1)
    expect((await mockApi.queue()).every((i) => !i.live_run)).toBe(true)

    await mockApi.startRun('HH-0003')
    const queue = await mockApi.queue()
    expect(queue.filter((i) => i.live_run).map((i) => i.plan_id)).toEqual(['PLAN-0003-2'])
    // The approved plan is no longer a row of the queue, so the tile no longer counts it.
    expect((await mockApi.metrics()).approved).toBe(await approvedRows())
    expect((await mockApi.metrics()).plans_prepared).toBe(queue.length)
  })
})

describe('words a person reads', () => {
  it('names the approver and the role they act in, never a user id or a sign-in', async () => {
    const { plan } = await mockApi.plan('PLAN-0003-1')
    const approved = await mockApi.approve('PLAN-0003-1', shown(plan))
    expect(approved.plan.approval?.rule_results[0]?.message).toBe('This plan is not in full review, so Maya Okafor, advisor, may approve it.')
    const refused = await refusal(mockApi.approve('PLAN-0031-1', shown((await mockApi.plan('PLAN-0031-1')).plan, { reason: NOTE })))
    expect(refused.message).toContain('Maya Okafor is acting as advisor.')
    expect(refused.message).not.toMatch(/signed in|advisor-1/)
  })

  it('does not say a plan that cannot be approved is waiting for a review', async () => {
    const last = async (planId: string) => (await mockApi.planAudit(planId)).findLast((e) => e.kind === 'approval.requested')?.title
    expect(await last('PLAN-0023-1')).toBe('Kept for the advisor to read. The plan is on hold and cannot be approved')
    expect(await last('PLAN-0019-1')).toBe('Kept for the advisor to read. The plan is a data request and cannot be approved')
    expect(await last('PLAN-0007-1')).toBe('Waiting for an advisor to review')
  })

  it('names the advisor whose edit was refused', async () => {
    const edit = { recommendation_id: (await mockApi.plan('PLAN-0007-1')).plan.recommendations[0]!.recommendation_id, field: 'amount' as const, old: 105000, new: 150000 }
    await mockApi.validateEdits('PLAN-0007-1', { edits: [edit] })
    const refused = (await mockApi.planAudit('PLAN-0007-1')).findLast((e) => e.kind === 'edit.denied')
    expect(refused?.title).toMatch(/^Maya Okafor's edit refused by R3-cash-floor: /)
  })

  it('does not call a released document a draft for review', async () => {
    const { plan } = await mockApi.plan('PLAN-0003-1')
    await mockApi.approve('PLAN-0003-1', shown(plan))
    const document = await mockApi.planDraft('PLAN-0003-1')
    expect(document.status).toBe('released')
    expect(document.body_markdown).not.toContain('Draft for advisor review')
    expect(document.body_markdown).toContain('Version 1. For the advisor, not for the customer.')
  })
})

describe('full review needs a supervisor', () => {
  it('says so before the click: the advisor may not approve, the supervisor may', async () => {
    const full = (await mockApi.plan('PLAN-0042-1')).plan
    const fast = (await mockApi.plan('PLAN-0007-1')).plan
    const advisor = (await mockApi.status()).user
    expect(advisor.role).toBe('advisor')
    expect(approver(full, advisor)).toEqual({ needsSupervisor: true, mayApprove: false })
    expect(approver(fast, advisor)).toEqual({ needsSupervisor: false, mayApprove: true })
    expect(approver(full, undefined).mayApprove).toBe(false) // not yet known who is acting: do not offer it
    setCurrentUserId('supervisor-1')
    const supervisor = (await mockApi.status()).user
    expect(supervisor.role).toBe('supervisor')
    expect(approver(full, supervisor)).toEqual({ needsSupervisor: true, mayApprove: true })
  })

  it('refuses the advisor with 403 and rule R8, and releases nothing', async () => {
    const { plan } = await mockApi.plan('PLAN-0042-1')
    const refused = await refusal(mockApi.approve('PLAN-0042-1', shown(plan, { reason: NOTE })))
    expect(refused.status).toBe(403)
    expect(refused.body).toMatchObject({ allowed: false, results: [{ rule_id: 'R8-full-review-approver', outcome: 'deny' }] })
    expect((await mockApi.plan('PLAN-0042-1')).plan.status).toBe('ready')
    const last = (await mockApi.planAudit('PLAN-0042-1')).at(-1)!
    expect(last.kind).toBe('approval.denied')
    expect(last.payload).toMatchObject({ reason: 'forbidden', rule_id: 'R8-full-review-approver', user_id: 'advisor-1', user_role: 'advisor' })
    expect((await mockApi.metrics()).policy_denials).toBeGreaterThan(0)
  })

  it('lets the supervisor approve with a note, and not without one', async () => {
    setCurrentUserId('supervisor-1')
    const { plan } = await mockApi.plan('PLAN-0042-1')
    expect((await refusal(mockApi.approve('PLAN-0042-1', shown(plan)))).status).toBe(409)
    const approved = await mockApi.approve('PLAN-0042-1', shown(plan, { reason: NOTE }))
    expect(approved.plan.status).toBe('released')
    expect(approved.plan.approval).toMatchObject({ reason: NOTE, approver: { role: 'supervisor', name: 'Daniel Reyes' } })
  })

  it('does not let an edit move a plan past full review', async () => {
    // HH-0031 is in full review for two refusals, with nothing dropped. A smaller amount passes
    // every rule, and the plan is still a full review that the advisor may not approve.
    const refusedTwice = (await mockApi.plan('PLAN-0031-1')).plan
    expect(refusedTwice.dropped_statements).toEqual([])
    const first = refusedTwice.recommendations.find((r) => r.kind === 'invest_cash')!
    const less = { recommendation_id: first.recommendation_id, field: 'amount' as const, old: first.amount, new: 40000 }
    expect((await mockApi.validateEdits('PLAN-0031-1', { edits: [less] })).allowed).toBe(true)
    const kept = await refusal(mockApi.approve('PLAN-0031-1', shown(refusedTwice, { edits: [less], reason: NOTE })))
    expect(kept.status).toBe(403)
    expect((await mockApi.plan('PLAN-0031-1')).plan).toMatchObject({ lane: 'full_review', status: 'ready', version: 1 })

    // An edit that makes a full-review plan small does not take it out of full review.
    const full = (await mockApi.plan('PLAN-0042-1')).plan
    const invest = full.recommendations.find((r) => r.kind === 'invest_cash')!
    const smaller = { recommendation_id: invest.recommendation_id, field: 'amount' as const, old: invest.amount, new: 50000 }
    const stillRefused = await refusal(mockApi.approve('PLAN-0042-1', shown(full, { edits: [smaller], reason: NOTE })))
    expect(stillRefused.status).toBe(403)
    expect((await mockApi.plan('PLAN-0042-1')).plan).toMatchObject({ lane: 'full_review', status: 'ready', version: 1 })
    // The supervisor may approve the edited plan, and it is still recorded as a full review.
    setCurrentUserId('supervisor-1')
    const approved = await mockApi.approve('PLAN-0042-1', shown(full, { edits: [smaller], reason: NOTE }))
    expect(approved.plan).toMatchObject({ status: 'released', lane: 'full_review' })
    expect(approved.plan.recommendations.find((r) => r.kind === 'invest_cash')?.amount).toBe(50000)
  })
})

describe('the checks are visible', () => {
  it('shows the one dropped statement on HH-0042, dropped by code, and nowhere else', async () => {
    const { plan } = await mockApi.plan('PLAN-0042-1')
    expect(plan.dropped_statements).toHaveLength(1)
    expect(plan.dropped_statements[0]?.reason).toMatch(/^quotes a figure that is not in the cited evidence: \$/)
    expect(plan.checker).toMatchObject({ passed: false, statements_dropped: 1, statements_unconfirmed: 0 })
    expect(plan.lane_reasons.some((r) => r.includes('The evidence check dropped 1 statement'))).toBe(true)
    const dropped = (await mockApi.planAudit('PLAN-0042-1')).filter((e) => e.kind === 'statement.dropped')
    expect(dropped.map((e) => e.actor)).toEqual(['system:policy'])
    // The audit log keeps the sentence as the planner wrote it. That row is marked, and tagged once the drop is known.
    const audit = await mockApi.planAudit('PLAN-0042-1')
    const wrote = audit.filter((e) => e.kind === 'finding.added' || e.kind === 'question.added')
    expect(wrote.length).toBeGreaterThan(5)
    expect(wrote.every((e) => e.payload.unchecked_model_text === true && e.title.includes('not yet checked'))).toBe(true)
    const wrong = wrote.filter((e) => e.payload.text === plan.dropped_statements[0]?.statement.text)
    expect(wrong).toHaveLength(1)
    const labels = (e: (typeof audit)[number]) => uncheckedTags(e, droppedSentences(audit)).map((t) => t.label)
    expect(labels(wrong[0]!)).toEqual([NOT_YET_CHECKED, LATER_DROPPED])
    expect(wrote.filter((e) => e !== wrong[0]).every((e) => labels(e).join() === NOT_YET_CHECKED)).toBe(true)
    // The dropped sentence is not shown as fact anywhere in the plan.
    const kept = [...plan.summary, ...plan.findings, ...plan.open_questions, ...plan.recommendations.flatMap((r) => r.rationale)].map((s) => s.text)
    expect(kept).not.toContain(plan.dropped_statements[0]?.statement.text)
    const queue = await mockApi.queue()
    for (const item of queue.filter((q) => q.household_id !== 'HH-0042')) {
      const other = (await mockApi.plan(item.plan_id)).plan
      expect(other.dropped_statements).toEqual([])
      expect(other.checker?.passed).toBe(true)
    }
  })
})

describe('the controls and the labels', () => {
  it('lists the real rules, scopes, tool catalogue and limits', async () => {
    const controls = await mockApi.controls()
    expect(controls.rules.map((r) => r.rule_id.split('-')[0])).toEqual(Array.from({ length: 13 }, (_, i) => `R${i + 1}`))
    expect(controls.tools).toHaveLength(22)
    expect(controls.tools.filter((t) => t.local).map((t) => t.name.split('.')[0])).toEqual(['plan', 'plan', 'plan', 'plan', 'book', 'book', 'book', 'catalogue', 'catalogue'])
    expect(controls.tools.filter((t) => t.writes).every((t) => t.guards.length > 0)).toBe(true)
    expect(controls.agents.filter((a) => a.discovers).map((a) => a.agent)).toEqual(['agent:ask'])
    expect(controls.agents.filter((a) => a.can_write).map((a) => a.agent)).toEqual(['system:release'])
    expect(controls.limits).toEqual({ agent_tools_enabled: true, disabled_tools: [], max_tool_calls: 60, max_model_calls: 20 })
  })

  it('has plain words for every rule, tool and audit kind the controls and the mock use', async () => {
    const controls = await mockApi.controls()
    expect(controls.rules.map((r) => r.rule_id).filter((id) => !RULE_IDS.includes(id))).toEqual([])
    expect(controls.tools.map((t) => t.name).filter((name) => !TOOL_NAMES.includes(name))).toEqual([])
    const kinds = new Set((await mockApi.audit({ limit: 2000 })).map((e) => e.kind))
    expect([...kinds].filter((k) => !EVENT_KINDS.includes(k))).toEqual([])
    for (const kind of ['approval.denied', 'model.denied']) expect(EVENT_KINDS).toContain(kind)
  })
})

describe('the Ask agent', () => {
  it('says when it looked up a tool to answer', async () => {
    const answer = await mockApi.ask({ question: 'What is the chance of meeting this household\u2019s goals?', plan_id: 'PLAN-0007-1' })
    expect(answer.tools_found).toEqual(['planning.project_plan'])
    expect(answer.tools_used).toEqual(['book.get_plan', 'catalogue.find_tools', 'planning.project_plan'])
    expect(answer.answer_markdown).toContain('if nothing changes')
    const cash = await mockApi.ask({ question: 'Why this amount and not more?', household_id: 'HH-0007' })
    expect(cash.tools_found).toEqual([])
    expect(await mockApi.askSuggestions({ householdId: 'HH-0007' })).toContain('What is the chance of meeting this household\u2019s goals?')
  })
})
