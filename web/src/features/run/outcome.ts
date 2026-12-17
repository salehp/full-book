// How a run ended, for the closing card of the run screen. The card follows
// from the run's own events, which carry the plan's lane and status at each
// step. A live run ends when the plan is handed to a person. A replay of an
// older run can end with that person's decision and the release, and the card
// must say so. A decision is written to the plan's own run, so the events of
// the run are the whole story and no second request is needed.

import type { AuditEvent } from '../../api/types'
import { cannotBeApproved } from '../../lib/events'
import { plural } from '../../lib/format'
import { laneMeaning } from '../../lib/labels'

export type Outcome = 'failed' | 'released' | 'approved' | 'rejected' | 'fast' | 'full_review' | 'ready' | 'data_request' | 'hold' | 'finished'

/** The plan's lane and status, as far as the events of its run say. */
export interface PlanState {
  status?: string | null
  lane?: string | null
}

export interface Closing {
  outcome: Outcome
  title: string
  body: string
}

const text = (v: unknown): string | null => (typeof v === 'string' && v ? v : null)

/** The plan's lane and status as the run's events leave them. A later event overrides an earlier one. */
export function stateFromEvents(events: AuditEvent[]): PlanState {
  let status: string | null = null
  let lane: string | null = null
  for (const e of events) {
    const p = e.payload
    if (e.kind === 'plan.routed' || e.kind === 'approval.requested') {
      lane = text(p.lane) ?? lane
      status = text(p.status) ?? (e.kind === 'approval.requested' ? 'ready' : status)
    } else if (e.kind === 'approval.recorded') {
      lane = text(p.lane) ?? lane
      status = p.decision === 'rejected' ? 'rejected' : 'approved'
    } else if (e.kind === 'draft.released') status = 'released'
    else if (e.kind === 'run.completed') status = text(p.plan_status) ?? status
    else if (e.kind === 'run.failed') status = 'failed'
  }
  return { status, lane }
}

/** How the run ended. `runFailed` is the run's own status, for a run that stopped without writing that it failed. */
export function runOutcome(events: AuditEvent[], runFailed = false): Outcome {
  const { status, lane } = stateFromEvents(events)
  if (runFailed || status === 'failed' || events.some((e) => e.kind === 'run.failed')) return 'failed'
  if (status === 'released') return 'released'
  if (status === 'approved') return 'approved'
  if (status === 'rejected') return 'rejected'
  if (cannotBeApproved({ lane, status })) return lane === 'hold' || status === 'held' ? 'hold' : 'data_request'
  if (status === 'ready') return lane === 'fast' ? 'fast' : lane === 'full_review' ? 'full_review' : 'ready'
  return 'finished'
}

const DRAFT_NAMES: Record<string, string> = { plan: 'the plan draft', meeting_invite: 'the meeting invitation draft' }
const capital = (s: string) => s.charAt(0).toUpperCase() + s.slice(1)

function list(names: string[]): string {
  return names.length <= 1 ? names.join('') : `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`
}

/** The closing card: a heading and a sentence or two that are true of this run and this plan. */
export function closingCard(events: AuditEvent[], runFailed = false): Closing {
  const outcome = runOutcome(events, runFailed)
  const decision = events.findLast((e) => e.kind === 'approval.recorded')
  const who = text(decision?.payload.approver_name) ?? 'A person'
  const edits = typeof decision?.payload.edits === 'number' && decision.payload.edits > 0 ? ` with ${plural(decision.payload.edits, 'edit')}` : ''
  const released = [...new Set(events.filter((e) => e.kind === 'draft.released').map((e) => DRAFT_NAMES[String(e.payload.kind)] ?? 'a draft'))]
  const nothing = 'Nothing has been released. That takes a person’s approval.'
  switch (outcome) {
    case 'failed':
      return { outcome, title: 'The run failed.', body: 'Nothing was released. The events above show where it stopped.' }
    case 'released':
      return {
        outcome,
        title: 'The plan is approved and released.',
        body: `${who} approved the plan${edits}. ${released.length > 0 ? `${capital(list(released))} ${released.length === 1 ? 'was' : 'were'} released to the advisor.` : 'Its drafts were released to the advisor.'} Nothing was sent to a customer.`,
      }
    case 'approved':
      return { outcome, title: 'The plan is approved.', body: `${who} approved the plan${edits}. Its drafts are released to the advisor next. Nothing is sent to a customer.` }
    case 'rejected':
      return { outcome, title: 'The plan was rejected.', body: `${who} rejected the plan. Nothing was released.` }
    case 'fast':
      return { outcome, title: 'The plan is ready for review in the fast lane.', body: `An advisor can approve it. ${nothing}` }
    case 'full_review':
      return { outcome, title: 'The plan is ready for full review.', body: `Only a supervisor can approve it. ${nothing}` }
    case 'ready':
      return { outcome, title: 'The plan is ready for review.', body: nothing }
    case 'data_request':
      return { outcome, title: 'The plan is a data request.', body: `${laneMeaning.data_request} Nothing has been released.` }
    case 'hold':
      return { outcome, title: 'The plan is on hold.', body: `${laneMeaning.hold} Nothing has been released.` }
    default:
      return { outcome, title: 'The run has finished.', body: 'Nothing has been released.' }
  }
}
