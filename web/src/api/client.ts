// The typed API. One interface, two implementations: HTTP against /api, and an
// in-browser mock when VITE_MOCK=1. Screens only ever see the interface.

import { ApiError } from './errors'
import { currentUserId } from './session'
import type {
  ApproveRequest,
  AskAnswer,
  AskRequest,
  AuditEvent,
  AuditFilters,
  ControlsView,
  Draft,
  DraftKind,
  EditValidationRequest,
  EditValidationResponse,
  HouseholdSummary,
  HouseholdView,
  Insight,
  Metrics,
  PlanDetail,
  QueueItem,
  RejectRequest,
  RunInfo,
  SystemStatus,
} from './types'

export { ApiError }

export interface RunStreamHandlers {
  onEvent: (event: AuditEvent) => void
  onDone: () => void
  onError: (message: string) => void
}

/**
 * What to read from the audit trail. The server applies every filter to the
 * whole trail before the limit, so an old row is found however many came after.
 */
export interface AuditQuery {
  limit?: number
  /** An agent id, or "user:<user_id>". */
  actor?: string
  kind?: string
  householdId?: string
  planId?: string
  /** False leaves out the rows that only record a person opening a screen. The server's default is true. */
  screenReads?: boolean
}

/** The query string for an audit read. Empty filters are left out. */
export function auditQueryString(query: AuditQuery = {}): string {
  const params = new URLSearchParams()
  params.set('limit', String(query.limit ?? 200))
  if (query.actor) params.set('actor', query.actor)
  if (query.kind) params.set('kind', query.kind)
  if (query.householdId) params.set('household_id', query.householdId)
  if (query.planId) params.set('plan_id', query.planId)
  if (query.screenReads != null) params.set('screen_reads', String(query.screenReads))
  return params.toString()
}

export interface Api {
  status(): Promise<SystemStatus>
  metrics(): Promise<Metrics>
  queue(): Promise<QueueItem[]>
  plan(planId: string): Promise<PlanDetail>
  reviewOpened(planId: string): Promise<{ ok: boolean }>
  validateEdits(planId: string, body: EditValidationRequest): Promise<EditValidationResponse>
  approve(planId: string, body: ApproveRequest): Promise<PlanDetail>
  reject(planId: string, body: RejectRequest): Promise<PlanDetail>
  planAudit(planId: string): Promise<AuditEvent[]>
  /** One of the plan's two drafts: the plan document, or the meeting invitation. */
  planDraft(planId: string, kind?: DraftKind): Promise<Draft>
  startRun(householdId: string): Promise<RunInfo>
  run(runId: string): Promise<RunInfo>
  /** Opens the event stream of a run. Returns a function that closes it. */
  runEvents(runId: string, replay: boolean, handlers: RunStreamHandlers): () => void
  households(covered?: boolean): Promise<HouseholdSummary[]>
  household(householdId: string): Promise<HouseholdView>
  insights(): Promise<Insight[]>
  ask(body: AskRequest): Promise<AskAnswer>
  askSuggestions(context: { householdId?: string | null; planId?: string | null }): Promise<string[]>
  /** The audit trail, newest first, filtered on the server. */
  audit(query?: AuditQuery): Promise<AuditEvent[]>
  /** Every actor and kind in the whole trail, for the filter lists. */
  auditFilters(): Promise<AuditFilters>
  controls(): Promise<ControlsView>
}

const BASE = '/api'

async function request<T>(method: string, path: string, body?: unknown): Promise<T> {
  let response: Response
  try {
    response = await fetch(`${BASE}${path}`, {
      method,
      headers: {
        Accept: 'application/json',
        'X-User': currentUserId(),
        ...(body === undefined ? {} : { 'Content-Type': 'application/json' }),
      },
      body: body === undefined ? undefined : JSON.stringify(body),
    })
  } catch {
    throw new ApiError(0, 'The Full Book service did not answer. Check that it is running.')
  }
  const text = await response.text()
  let parsed: unknown = undefined
  if (text) {
    try {
      parsed = JSON.parse(text)
    } catch {
      parsed = text
    }
  }
  // A dev proxy with no backend behind it answers 500 with no body, and a
  // gateway answers 502 to 504. Both mean the service is not there.
  if ([502, 503, 504].includes(response.status) || (response.status === 500 && !text)) {
    throw new ApiError(0, 'The Full Book service did not answer. Check that it is running.')
  }
  if (!response.ok) {
    const detail =
      parsed && typeof parsed === 'object' && 'detail' in parsed && typeof parsed.detail === 'string'
        ? parsed.detail
        : response.status === 404
          ? 'That record was not found.'
          : `The service answered with an error (${response.status}).`
    throw new ApiError(response.status, detail, parsed)
  }
  return parsed as T
}

const enc = encodeURIComponent

export const httpApi: Api = {
  status: () => request('GET', '/status'),
  metrics: () => request('GET', '/metrics'),
  queue: () => request('GET', '/queue'),
  plan: (id) => request('GET', `/plans/${enc(id)}`),
  reviewOpened: (id) => request('POST', `/plans/${enc(id)}/review-opened`),
  validateEdits: (id, body) => request('POST', `/plans/${enc(id)}/edits/validate`, body),
  approve: (id, body) => request('POST', `/plans/${enc(id)}/approve`, body),
  reject: (id, body) => request('POST', `/plans/${enc(id)}/reject`, body),
  planAudit: (id) => request('GET', `/plans/${enc(id)}/audit`),
  planDraft: (id, kind = 'plan') => request('GET', `/plans/${enc(id)}/draft${kind === 'plan' ? '' : `?kind=${enc(kind)}`}`),
  startRun: (household_id) => request('POST', '/runs', { household_id }),
  run: (id) => request('GET', `/runs/${enc(id)}`),
  runEvents(runId, replay, handlers) {
    const source = new EventSource(`${BASE}/runs/${enc(runId)}/events${replay ? '?replay=1' : ''}`)
    let finished = false
    source.addEventListener('audit', (e) => {
      try {
        handlers.onEvent(JSON.parse((e as MessageEvent<string>).data) as AuditEvent)
      } catch {
        // A line that is not JSON is skipped. The stream carries on.
      }
    })
    source.addEventListener('done', () => {
      finished = true
      source.close()
      handlers.onDone()
    })
    source.onerror = () => {
      if (finished) return
      // EventSource would reconnect and send the run again. Close instead.
      source.close()
      handlers.onError('The live stream stopped before the run finished.')
    }
    return () => {
      finished = true
      source.close()
    }
  },
  households: (covered) => request('GET', `/households${covered === undefined ? '' : `?covered=${covered}`}`),
  household: (id) => request('GET', `/households/${enc(id)}`),
  insights: () => request('GET', '/insights'),
  ask: (body) => request('POST', '/ask', body),
  askSuggestions: ({ householdId, planId }) => {
    const query = new URLSearchParams()
    if (householdId) query.set('household_id', householdId)
    if (planId) query.set('plan_id', planId)
    const qs = query.toString()
    return request('GET', `/ask/suggestions${qs ? `?${qs}` : ''}`)
  },
  audit: (query) => request('GET', `/audit?${auditQueryString(query)}`),
  auditFilters: () => request('GET', '/audit/filters'),
  controls: () => request('GET', '/controls'),
}

export const MOCK = import.meta.env.VITE_MOCK === '1'

// The mock is loaded only in mock mode, so a normal build does not carry it.
export const api: Api = MOCK ? (await import('../mock/server')).mockApi : httpApi
