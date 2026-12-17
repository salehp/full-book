// The filters of the audit trail screen. They are kept in the address, so a
// reload or a shared link shows the same rows. The server does the filtering,
// over the whole trail: the screen only says what to ask for.

import type { AuditQuery } from '../../api/client'
import type { AuditEvent } from '../../api/types'
import { count, plural } from '../../lib/format'

/** The most rows the screen asks for at once. */
export const AUDIT_LIMIT = 500

export interface AuditFilterState {
  /** An agent id or "user:<user_id>". Empty for everyone. */
  actor: string
  /** An event kind. Empty for every kind. */
  kind: string
  /** A household id (HH-0007) or a plan id (PLAN-0007-1), as typed. Empty for all. */
  about: string
  /** True to show the rows that only record a person opening a screen. They are left out by default. */
  screenReads: boolean
}

export const NO_FILTERS: AuditFilterState = { actor: '', kind: '', about: '', screenReads: false }

const HOUSEHOLD = /^HH-\d{4}$/
const PLAN = /^PLAN-\d{4}-\d+$/

export function readFilters(params: URLSearchParams): AuditFilterState {
  return {
    actor: params.get('who') ?? '',
    kind: params.get('what') ?? '',
    about: params.get('about') ?? '',
    screenReads: params.get('reads') === '1',
  }
}

/** The address for these filters. A filter that is not set is left out. */
export function writeFilters(state: AuditFilterState): URLSearchParams {
  const params = new URLSearchParams()
  if (state.actor) params.set('who', state.actor)
  if (state.kind) params.set('what', state.kind)
  if (state.about.trim()) params.set('about', state.about.trim())
  if (state.screenReads) params.set('reads', '1')
  return params
}

/** True when the household or plan box holds something that is neither a household id nor a plan id yet. */
export function aboutIsUnfinished(about: string): boolean {
  const text = about.trim().toUpperCase()
  return text !== '' && !HOUSEHOLD.test(text) && !PLAN.test(text)
}

/** What to ask the server for. Screen reads are left out unless the person asked for them. */
export function auditQuery(state: AuditFilterState, limit = AUDIT_LIMIT): AuditQuery {
  const about = state.about.trim().toUpperCase()
  return {
    limit,
    ...(state.actor ? { actor: state.actor } : {}),
    ...(state.kind ? { kind: state.kind } : {}),
    ...(PLAN.test(about) ? { planId: about } : HOUSEHOLD.test(about) ? { householdId: about } : {}),
    screenReads: state.screenReads,
  }
}

export function isFiltered(state: AuditFilterState): boolean {
  return state.actor !== '' || state.kind !== '' || state.about.trim() !== ''
}

/**
 * The choices of a filter list: everything the whole trail holds, as the
 * server lists it. The value chosen now is always among them, so a link to a
 * filter still shows what it filters by.
 */
export function choices(fromServer: string[] | undefined, chosen: string): string[] {
  return [...new Set([...(fromServer ?? []), ...(chosen ? [chosen] : [])])].sort()
}

/** The line beside the filters: how many rows are shown, and whether older ones were cut off. */
export function countSentence(events: AuditEvent[] | undefined, state: AuditFilterState, limit = AUDIT_LIMIT): string {
  if (!events) return ''
  const reads = state.screenReads ? '' : ' Screen reads are left out.'
  if (events.length >= limit) {
    return `The ${count(limit)} newest events${isFiltered(state) ? ' that match' : ''}. Narrow the filters to see older ones.${reads}`
  }
  if (isFiltered(state)) return `${plural(events.length, 'event')} ${events.length === 1 ? 'matches' : 'match'}, from the whole audit trail.${reads}`
  return `${plural(events.length, 'event')}.${reads}`
}
