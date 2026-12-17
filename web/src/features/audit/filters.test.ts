import { beforeEach, describe, expect, it } from 'vitest'
import { auditQueryString } from '../../api/client'
import type { AuditEvent } from '../../api/types'
import { mockApi, resetMock, searchAudit } from '../../mock/server'
import { AUDIT_LIMIT, NO_FILTERS, aboutIsUnfinished, auditQuery, choices, countSentence, readFilters, writeFilters } from './filters'

const row = (event_id: number, actor: string, kind: string, more: Partial<AuditEvent> = {}): AuditEvent =>
  ({ event_id, actor, kind, run_id: 'RUN-1', plan_id: null, household_id: null, payload: {}, ...more }) as AuditEvent

describe('the audit filters', () => {
  it('asks the server to filter, and leaves screen reads out unless they are asked for', () => {
    expect(auditQuery(NO_FILTERS)).toEqual({ limit: AUDIT_LIMIT, screenReads: false })
    expect(auditQueryString(auditQuery(NO_FILTERS))).toBe(`limit=${AUDIT_LIMIT}&screen_reads=false`)
    const decided = { ...NO_FILTERS, actor: 'user:supervisor-1', kind: 'approval.recorded' }
    expect(auditQueryString(auditQuery(decided))).toBe(`limit=${AUDIT_LIMIT}&actor=user%3Asupervisor-1&kind=approval.recorded&screen_reads=false`)
    expect(auditQuery({ ...NO_FILTERS, screenReads: true }).screenReads).toBe(true)
  })

  it('reads a household or a plan from one box', () => {
    expect(auditQuery({ ...NO_FILTERS, about: ' hh-0042 ' })).toMatchObject({ householdId: 'HH-0042' })
    expect(auditQuery({ ...NO_FILTERS, about: 'PLAN-0042-1' })).toMatchObject({ planId: 'PLAN-0042-1' })
    expect(auditQuery({ ...NO_FILTERS, about: 'HH-00' })).toEqual({ limit: AUDIT_LIMIT, screenReads: false })
    expect([aboutIsUnfinished(''), aboutIsUnfinished('HH-00'), aboutIsUnfinished('HH-0042'), aboutIsUnfinished('plan-0042-2')]).toEqual([false, true, false, false])
  })

  it('keeps the filters in the address, so a reload shows the same rows', () => {
    const state = { actor: 'user:advisor-1', kind: 'edit.denied', about: 'HH-0007', screenReads: true }
    expect(writeFilters(state).toString()).toBe('who=user%3Aadvisor-1&what=edit.denied&about=HH-0007&reads=1')
    expect(readFilters(writeFilters(state))).toEqual(state)
    expect(writeFilters(NO_FILTERS).toString()).toBe('')
    expect(readFilters(new URLSearchParams())).toEqual(NO_FILTERS)
  })

  it('offers every actor and kind the server lists, and the one chosen now', () => {
    expect(choices(['system:policy', 'agent:insight'], '')).toEqual(['agent:insight', 'system:policy'])
    expect(choices(['agent:insight'], 'user:supervisor-1')).toEqual(['agent:insight', 'user:supervisor-1'])
    expect(choices(undefined, '')).toEqual([])
  })

  it('says how many rows match and whether older ones were cut off', () => {
    const one = [row(1, 'user:advisor-1', 'approval.recorded')]
    expect(countSentence(undefined, NO_FILTERS)).toBe('')
    expect(countSentence(one, NO_FILTERS)).toBe('1 event. Screen reads are left out.')
    expect(countSentence(one, { ...NO_FILTERS, kind: 'approval.recorded', screenReads: true })).toBe('1 event matches, from the whole audit trail.')
    expect(countSentence([], { ...NO_FILTERS, kind: 'edit.denied' })).toBe('0 events match, from the whole audit trail. Screen reads are left out.')
    const full = Array.from({ length: 3 }, (_, i) => row(i + 1, 'agent:planner', 'tool.called'))
    expect(countSentence(full, { ...NO_FILTERS, screenReads: true }, 3)).toBe('The 3 newest events. Narrow the filters to see older ones.')
    expect(countSentence(full, { ...NO_FILTERS, actor: 'agent:planner', screenReads: true }, 3)).toBe('The 3 newest events that match. Narrow the filters to see older ones.')
  })
})

describe('the mock audit trail, filtered as the server filters it', () => {
  beforeEach(() => resetMock())

  it('applies the filters before the limit, so an old row is still found', () => {
    const events = [
      row(1, 'user:supervisor-1', 'approval.recorded', { plan_id: 'PLAN-0042-1', household_id: 'HH-0042' }),
      row(2, 'system:release', 'draft.released', { plan_id: 'PLAN-0042-1', household_id: 'HH-0042' }),
      ...Array.from({ length: 300 }, (_, i) => row(i + 3, 'user:supervisor-1', i % 2 ? 'tool.result' : 'tool.called', { run_id: 'screen-reads' })),
    ]
    // The newest 200 rows hold no decision, so a limit applied before the filters would hide it.
    expect(searchAudit(events, { limit: 200 }).some((e) => e.kind === 'approval.recorded')).toBe(false)
    expect(searchAudit(events, { limit: 200, actor: 'user:supervisor-1', kind: 'approval.recorded' }).map((e) => e.event_id)).toEqual([1])
    expect(searchAudit(events, { limit: 200, planId: 'PLAN-0042-1' }).map((e) => e.event_id)).toEqual([2, 1])
    expect(searchAudit(events, { limit: 200, householdId: 'HH-0007' })).toEqual([])
    // With the screen reads left out, the decision and its release are the whole default view.
    expect(searchAudit(events, { limit: 200, screenReads: false }).map((e) => e.kind)).toEqual(['draft.released', 'approval.recorded'])
    expect(searchAudit(events, { limit: 200, screenReads: true })).toHaveLength(200)
  })

  it('finds the overnight refusal and the checker verdict of a seeded plan, and lists every actor and kind', async () => {
    const refusals = await mockApi.audit({ kind: 'recommendation.denied', householdId: 'HH-0007' })
    expect(refusals.length).toBeGreaterThan(0)
    expect(refusals.every((e) => e.kind === 'recommendation.denied' && e.household_id === 'HH-0007')).toBe(true)
    expect((await mockApi.audit({ kind: 'checker.verdict', planId: 'PLAN-0007-1' })).map((e) => e.actor)).toEqual(['agent:checker'])
    const lists = await mockApi.auditFilters()
    const everything = await mockApi.audit({ limit: 100000 })
    expect(lists.actors).toEqual([...new Set(everything.map((e) => e.actor))].sort())
    expect(lists.kinds).toEqual([...new Set(everything.map((e) => e.kind))].sort())
    expect(lists.actors).toContain('agent:insight')
  })
})
