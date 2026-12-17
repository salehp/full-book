// How an audit event reads on screen. The backend writes a title for every
// event, but some titles carry a raw tool name or rule id. Where the payload
// says enough, the title is rebuilt in words and the id is shown beside it.

import type { AuditEvent, RuleResult } from '../api/types'
import { plural, tidy } from './format'
import { namePortfolios, refusalSentence, ruleName, toolLabel } from './labels'

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v)

/**
 * Rule results anywhere in an event's payload. The backend also writes a
 * refusal flat on the payload, as rule_id and message. That counts as one.
 */
export function ruleResultsIn(payload: Record<string, unknown>): RuleResult[] {
  const looksRight = (v: unknown): v is RuleResult => isRecord(v) && 'rule_id' in v && 'outcome' in v && 'message' in v
  const out: RuleResult[] = []
  const visit = (v: unknown, depth: number) => {
    if (depth > 3 || v == null) return
    if (looksRight(v)) out.push({ ...v, facts: v.facts ?? {}, max_allowed: v.max_allowed ?? null })
    else if (Array.isArray(v)) v.forEach((x) => visit(x, depth + 1))
    else if (isRecord(v)) Object.values(v).forEach((x) => visit(x, depth + 1))
  }
  visit(payload, 0)
  if (out.length === 0 && typeof payload.rule_id === 'string' && typeof payload.message === 'string') {
    out.push({
      rule_id: payload.rule_id,
      rule_version: typeof payload.rule_version === 'string' ? payload.rule_version : '',
      title: typeof payload.rule_title === 'string' ? payload.rule_title : ruleName(payload.rule_id),
      outcome: 'deny',
      message: payload.message,
      facts: isRecord(payload.facts) ? payload.facts : {},
      max_allowed: typeof payload.max_allowed === 'number' ? payload.max_allowed : null,
    })
  }
  return out
}

// ---- text a model wrote that no check had read when the row was written ----
//
// The audit log keeps what the planner wrote, because it is the record. Such a
// row is marked `unchecked_model_text` by the backend. Every screen that shows
// the row shows the tags below, so it never reads as a checked fact. A plan's
// own content is not built from these rows: it comes from the plan, after the
// check step.

export const NOT_YET_CHECKED = 'Not yet checked'
export const LATER_DROPPED = 'Later dropped by the check'
export const PARTLY_DROPPED = 'Partly dropped by the check later'

export interface EventTag {
  label: string
  tone: 'brass' | 'rust'
}

// These two kinds always hold a sentence the model wrote, mark or no mark.
const ALWAYS_UNCHECKED = new Set(['finding.added', 'question.added'])

const oneLine = (text: string) => text.split(/\s+/).filter(Boolean).join(' ')

/** True for a row that holds model text no check had read when it was written. */
export function isUncheckedModelText(event: AuditEvent): boolean {
  return event.payload.unchecked_model_text === true || ALWAYS_UNCHECKED.has(event.kind)
}

/** The sentences a model wrote that a row carries: its own text, or the text in a tool call's arguments. */
export function modelSentences(event: AuditEvent): string[] {
  const out: string[] = []
  const take = (v: unknown) => {
    if (typeof v === 'string' && v.trim()) out.push(oneLine(v))
  }
  const from = (holder: Record<string, unknown>) => {
    take(holder.text)
    for (const key of ['rationale', 'summary']) {
      const list = holder[key]
      if (Array.isArray(list)) list.forEach((item) => isRecord(item) && take(item.text))
    }
  }
  from(event.payload)
  if (isRecord(event.payload.arguments)) from(event.payload.arguments)
  return out
}

/** The sentences the check step dropped, from the `statement.dropped` rows among these events. */
export function droppedSentences(events: AuditEvent[]): Set<string> {
  const dropped = new Set<string>()
  for (const e of events) if (e.kind === 'statement.dropped' && typeof e.payload.text === 'string') dropped.add(oneLine(e.payload.text))
  return dropped
}

/**
 * The tags a row of unchecked model text must carry on every screen. None for
 * any other row. `dropped` comes from `droppedSentences` over the same list.
 */
export function uncheckedTags(event: AuditEvent, dropped: ReadonlySet<string> = new Set()): EventTag[] {
  if (event.kind === 'statement.dropped' || !isUncheckedModelText(event)) return []
  const tags: EventTag[] = [{ label: NOT_YET_CHECKED, tone: 'brass' }]
  const sentences = modelSentences(event)
  const gone = sentences.filter((s) => dropped.has(s)).length
  if (gone > 0) tags.push({ label: gone === sentences.length ? LATER_DROPPED : PARTLY_DROPPED, tone: 'rust' })
  return tags
}

/** The tool an event is about, if any, for the small mono text beside the title. */
export function eventTool(event: AuditEvent): string | null {
  return typeof event.payload.tool === 'string' ? event.payload.tool : null
}

// ---- refusals ----

/**
 * Every kind of event in which something was refused: a proposal, a tool call,
 * an advisor's edit, an approval or a model call. The run screen draws each
 * one as a refusal and counts exactly these, so its figure matches its rows.
 */
export const REFUSAL_KINDS: ReadonlySet<string> = new Set(['recommendation.denied', 'tool.denied', 'edit.denied', 'approval.denied', 'model.denied'])

export function isRefusal(event: AuditEvent): boolean {
  return REFUSAL_KINDS.has(event.kind)
}

/** True for a plan that no one can approve: a data request, or a plan on hold. `from` is a plan, or a payload that carries its lane and status. */
export function cannotBeApproved(from: { lane?: unknown; status?: unknown }): boolean {
  return from.lane === 'data_request' || from.lane === 'hold' || from.status === 'needs_data' || from.status === 'held'
}

// ---- titles ----

/**
 * The title the policy gave each proposal it accepted, by the id of the
 * proposal's own event. The planner's proposal and the accepted
 * recommendation are one thing, so both rows can carry one title. A proposal
 * that was refused is not in the map and keeps its own words. Pass the result
 * to `eventTitle` with the list it was worked out from.
 */
export function acceptedTitles(events: AuditEvent[]): Map<number, string> {
  const titles = new Map<number, string>()
  // The proposal of each run that has no verdict yet. The verdict is the next accepted or refused row of that run.
  const waiting = new Map<string, AuditEvent>()
  for (const e of [...events].sort((a, b) => a.event_id - b.event_id)) {
    const run = e.run_id ?? ''
    if (e.kind === 'recommendation.proposed') waiting.set(run, e)
    else if (e.kind === 'recommendation.accepted' || e.kind === 'recommendation.denied') {
      const proposed = waiting.get(run)
      if (proposed && e.kind === 'recommendation.accepted' && typeof e.payload.title === 'string' && e.payload.title) titles.set(proposed.event_id, e.payload.title)
      waiting.delete(run)
    }
  }
  return titles
}

const text = (v: unknown): string | null => (typeof v === 'string' && v.trim() ? v : null)

function titleOf(event: AuditEvent, accepted?: ReadonlyMap<number, string>): string {
  const p = event.payload
  const tool = eventTool(event)
  const denial = ruleResultsIn(p).find((r) => r.outcome === 'deny')
  switch (event.kind) {
    case 'tool.called':
      return tool ? toolLabel(tool) : tidy(event.title)
    case 'tool.result':
      if (!tool) return tidy(event.title)
      if (p.ok === false) return `${toolLabel(tool)}: the tool failed. ${typeof p.error === 'string' ? p.error : ''}`.trim()
      return Array.isArray(p.evidence_refs) ? `${toolLabel(tool)}: returned ${plural(p.evidence_refs.length, 'record')}` : tidy(event.title)
    case 'recommendation.proposed': {
      // A portfolio is named, never shown as an id, and the title is the accepted one where there is one.
      const title = accepted?.get(event.event_id) ?? text(p.title)
      return namePortfolios(tidy(title ? `Proposed: ${title}` : event.title))
    }
    case 'recommendation.accepted': {
      const title = text(p.title)
      return namePortfolios(tidy(title ? `Accepted: ${title}` : event.title))
    }
    case 'tool.denied':
    case 'recommendation.denied':
      return denial ? refusalSentence(denial) : tidy(event.title)
    case 'edit.denied': {
      // The row is already labelled "Edit refused". The title says whose edit and which rule, once.
      const who = text(p.user_name) ?? 'The advisor'
      return denial ? refusalSentence(denial).replace(/^Refused/, `${who}\u2019s edit refused`) : tidy(event.title)
    }
    case 'approval.denied': {
      // A person tried to approve and was refused: by a rule, or because the plan on screen was not the stored one.
      const who = typeof p.user_name === 'string' ? p.user_name : 'The advisor'
      if (denial) return `${who} could not approve. ${refusalSentence(denial)}`
      return typeof p.message === 'string' ? `${who} could not approve. ${tidy(p.message)}` : tidy(event.title)
    }
    case 'model.denied':
      return denial ? `Model call stopped. ${refusalSentence(denial)}` : tidy(event.title)
    case 'approval.requested':
      // A data request and a plan on hold wait for no approval.
      return cannotBeApproved(p) ? 'Kept for the advisor to read. This plan cannot be approved.' : tidy(event.title)
    default:
      return tidy(event.title)
  }
}

/**
 * The title of an event, the same on every screen. `accepted` comes from
 * `acceptedTitles` over the list the row is in. A row of unchecked model text
 * carries the "Not yet checked" tag, so its title does not say it a second time.
 */
export function eventTitle(event: AuditEvent, accepted?: ReadonlyMap<number, string>): string {
  const title = titleOf(event, accepted)
  return uncheckedTags(event).length > 0 ? title.replace(/,? not yet checked/i, '') : title
}
