import { describe, expect, it } from 'vitest'
import type { AuditEvent } from '../../api/types'
import { closingCard, runOutcome, stateFromEvents } from './outcome'

let id = 0
const event = (kind: string, payload: Record<string, unknown> = {}): AuditEvent => ({
  event_id: ++id,
  ts: '2026-12-15T02:05:00Z',
  run_id: 'RUN-1',
  plan_id: 'PLAN-0007-1',
  household_id: 'HH-0007',
  actor: 'system:release',
  kind,
  title: kind,
  payload,
  duration_ms: null,
  tokens_in: null,
  tokens_out: null,
  cost_usd: null,
  user_id: null,
})

// What the overnight job writes at the end of a run, for each lane.
const handedOver = (lane: string, status: string) => [event('run.started'), event('plan.routed', { lane, status }), event('draft.created', { kind: 'plan' }), event('approval.requested', { lane, status })]
const approved = [
  event('approval.recorded', { decision: 'approved', approver_name: 'Maya Okafor', lane: 'fast', edits: 0 }),
  event('draft.released', { kind: 'plan' }),
  event('draft.released', { kind: 'meeting_invite' }),
  event('run.completed', { plan_status: 'released' }),
]

describe('the closing card of a run', () => {
  it('says the plan is released when the run ends with an approval and the release', () => {
    // The replay of a run whose plan a person has since approved. It must not say "ready for review".
    const card = closingCard([...handedOver('fast', 'ready'), ...approved])
    expect(card.outcome).toBe('released')
    expect(card.title).toBe('The plan is approved and released.')
    expect(card.body).toBe('Maya Okafor approved the plan. The plan draft and the meeting invitation draft were released to the advisor. Nothing was sent to a customer.')
    expect(card.body).not.toContain('Nothing has been released')
  })

  it('counts the advisor’s edits in an approval', () => {
    const edited = [...handedOver('fast', 'ready'), event('approval.recorded', { decision: 'approved', approver_name: 'Maya Okafor', edits: 1 }), event('draft.released', { kind: 'plan' })]
    expect(closingCard(edited).body).toBe('Maya Okafor approved the plan with 1 edit. The plan draft was released to the advisor. Nothing was sent to a customer.')
  })

  it('says the plan was rejected', () => {
    const card = closingCard([...handedOver('full_review', 'ready'), event('approval.recorded', { decision: 'rejected', approver_name: 'Maya Okafor' }), event('run.completed', { plan_status: 'rejected' })])
    expect(card.outcome).toBe('rejected')
    expect(card.title).toBe('The plan was rejected.')
    expect(card.body).toBe('Maya Okafor rejected the plan. Nothing was released.')
  })

  it('names the lane of a plan that is ready for review, and who can approve it', () => {
    const fast = closingCard(handedOver('fast', 'ready'))
    expect(fast.title).toBe('The plan is ready for review in the fast lane.')
    expect(fast.body).toBe('An advisor can approve it. Nothing has been released. That takes a person’s approval.')
    const full = closingCard(handedOver('full_review', 'ready'))
    expect(full.title).toBe('The plan is ready for full review.')
    expect(full.body).toContain('Only a supervisor can approve it.')
  })

  it('does not say a data request or a plan on hold is ready for review', () => {
    const request = closingCard(handedOver('data_request', 'needs_data'))
    expect(request.outcome).toBe('data_request')
    expect(request.title).toBe('The plan is a data request.')
    expect(request.body).toContain('The plan cannot be approved.')
    const hold = closingCard(handedOver('hold', 'held'))
    expect(hold.outcome).toBe('hold')
    expect(hold.title).toBe('The plan is on hold.')
    expect(hold.body).toContain('the plan cannot be approved.')
    for (const card of [request, hold]) expect(`${card.title} ${card.body}`).not.toContain('ready for review')
  })

  it('says the run failed, from an event or from the run’s own status', () => {
    expect(closingCard([event('run.started'), event('run.failed', { error: 'The gateway did not answer.' })]).title).toBe('The run failed.')
    expect(runOutcome([event('run.started')], true)).toBe('failed')
  })

  it('makes no claim about a lane it has not seen', () => {
    expect(closingCard([event('run.started')]).title).toBe('The run has finished.')
    expect(closingCard([event('approval.requested')]).title).toBe('The plan is ready for review.')
    expect(stateFromEvents(handedOver('fast', 'ready'))).toEqual({ lane: 'fast', status: 'ready' })
  })
})
