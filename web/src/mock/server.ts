// The mock API. It keeps its state in memory, answers with a short delay, and
// behaves like the backend: edits are checked by the rules, an approval
// releases drafts and writes audit events, a run streams its events in order.
// Reloading the page starts again from the seeded overnight state.

import type { Api, AuditQuery, RunStreamHandlers } from '../api/client'
import { ApiError } from '../api/errors'
import { currentUserId } from '../api/session'
import type {
  Approval,
  AuditEvent,
  AuditFilters,
  Draft,
  EditInput,
  EditValidationResponse,
  Evidence,
  Insight,
  Lane,
  Metrics,
  Plan,
  PlanDetail,
  PlanSummary,
  QueueItem,
  RuleResult,
  RunInfo,
  User,
} from '../api/types'
import { money } from '../lib/format'
import { answer, suggestions } from './ask'
import { AS_OF, BANK, HOUSEHOLDS, household, isoAt, portfolio, type Household } from './book'
import { PLAN_SPECS, SCRIPTED, buildPlan, droppedReason, planDocument, titleFor, type PlanSpec } from './plans'
import { CONTROLS, RULEBOOK_VERSION, approverResult, decide } from './policy'

const USERS: Record<string, User> = {
  'advisor-1': { user_id: 'advisor-1', name: 'Maya Okafor', role: 'advisor', title: 'Senior Financial Advisor' },
  'supervisor-1': { user_id: 'supervisor-1', name: 'Daniel Reyes', role: 'supervisor', title: 'Supervising Principal' },
}

interface Stored {
  plan: Plan
  evidence: Record<string, Evidence>
}

interface State {
  plans: Map<string, Stored>
  latest: Map<string, string> // household id to its newest plan id
  runsFor: Map<string, number> // household id to the number of plan runs made for it
  drafts: Map<string, Draft>
  runs: Map<string, RunInfo & { endsAt: number }>
  events: AuditEvent[]
  insights: Insight[]
  reviewOpened: Set<string>
  asked: number
}

let state = seed()

function seed(): State {
  const s: State = {
    plans: new Map(),
    latest: new Map(),
    runsFor: new Map(),
    drafts: new Map(),
    runs: new Map(),
    events: [],
    insights: [],
    reviewOpened: new Set(),
    asked: 0,
  }
  // The insight scan runs first, then the planner works down the scores.
  HOUSEHOLDS.flatMap((h) => h.insights)
    .sort((a, b) => b.score - a.score)
    .forEach((insight, i) => {
      s.insights.push({ ...insight })
      s.events.push({
        event_id: i + 1,
        ts: new Date(new Date(isoAt(2, 0)).getTime() + i * 2600).toISOString(),
        run_id: 'RUN-INSIGHT-1',
        plan_id: null,
        household_id: insight.household_id,
        actor: 'agent:insight',
        kind: 'insight.created',
        title: titleFor('insight.created', { headline: insight.headline }),
        payload: { insight_id: insight.insight_id, kind: insight.kind, headline: insight.headline },
        duration_ms: null,
        tokens_in: null,
        tokens_out: null,
        cost_usd: null,
        user_id: null,
      })
    })
  const ordered = PLAN_SPECS.map((spec) => ({ spec, h: HOUSEHOLDS.find((x) => x.spec.n === spec.n)! })).sort(
    (a, b) => b.h.score.score - a.h.score.score,
  )
  ordered.forEach(({ spec, h }, i) => {
    const start = new Date(new Date(isoAt(2, 5)).getTime() + i * 47000).toISOString()
    store(s, h, spec, 1, start, 'waiting_approval')
  })
  return s
}

function store(s: State, h: Household, spec: PlanSpec, version: number, startIso: string, runStatus: RunInfo['status'], startedBy: string | null = null): RunInfo {
  const built = buildPlan(h, spec, version, startIso, s.events.length + 1)
  s.plans.set(built.plan.plan_id, { plan: built.plan, evidence: built.evidence })
  s.latest.set(h.id, built.plan.plan_id)
  s.runsFor.set(h.id, version)
  built.drafts.forEach((d) => s.drafts.set(d.draft_id, d))
  // Every row of a run names the person who started it. The overnight job has none.
  s.events.push(...built.events.map((e) => ({ ...e, user_id: startedBy })))
  s.insights.forEach((i) => {
    if (i.household_id === h.id) i.plan_id = built.plan.plan_id
  })
  const last = built.events.at(-1)!
  const run = {
    run_id: built.plan.run_id,
    kind: 'plan' as const,
    plan_id: built.plan.plan_id,
    household_id: h.id,
    status: runStatus,
    mode: 'scripted' as const,
    started_at: startIso,
    finished_at: null,
    started_by: startedBy,
    endsAt: new Date(last.ts).getTime(),
  }
  s.runs.set(run.run_id, run)
  return run
}

const wait = (ms: number) => new Promise((resolve) => setTimeout(resolve, ms))

/** Answer like a network call: a short delay, and a copy the caller may keep. */
async function reply<T>(make: () => T, ms = 160): Promise<T> {
  await wait(ms + Math.random() * 120)
  return structuredClone(make())
}

function user(): User {
  return USERS[currentUserId()]!
}

function stored(planId: string): Stored {
  const found = state.plans.get(planId)
  if (!found) throw new ApiError(404, `There is no plan ${planId}.`)
  return found
}

function need(householdId: string): Household {
  const h = household(householdId)
  if (!h) throw new ApiError(404, `There is no household ${householdId}.`)
  return h
}

// Every row written while a person acts names that person, as the backend's audit writer does.
function record(e: Pick<AuditEvent, 'run_id' | 'plan_id' | 'household_id' | 'actor' | 'kind'> & { payload?: Record<string, unknown>; duration_ms?: number }): void {
  const payload = e.payload ?? {}
  state.events.push({
    user_id: currentUserId(),
    run_id: e.run_id,
    plan_id: e.plan_id,
    household_id: e.household_id,
    actor: e.actor,
    kind: e.kind,
    title: titleFor(e.kind, payload),
    payload,
    duration_ms: e.duration_ms ?? null,
    tokens_in: null,
    tokens_out: null,
    cost_usd: null,
    event_id: state.events.length + 1,
    ts: new Date().toISOString(),
  })
}

function detail(planId: string): PlanDetail {
  const { plan, evidence } = stored(planId)
  const h = need(plan.household_id)
  return { plan, evidence, profile: h.profile, insights: state.insights.filter((i) => i.household_id === h.id) }
}

/**
 * The policy on the plan with the edits applied. `every` judges each
 * recommendation again, edited or not, as the backend does at approval.
 */
function checkEdits(plan: Plan, edits: EditInput[], every = false): EditValidationResponse {
  const h = need(plan.household_id)
  const results: RuleResult[] = []
  for (const rec of plan.recommendations) {
    const mine = edits.filter((e) => e.recommendation_id === rec.recommendation_id)
    if (mine.some((e) => e.field === 'remove')) continue
    if (mine.length === 0 && (!every || rec.kind === 'request_data' || rec.kind === 'consolidate_held_away')) continue
    const amount = mine.find((e) => e.field === 'amount')
    const pf = mine.find((e) => e.field === 'portfolio_id')
    results.push(
      ...decide(h, {
        kind: rec.kind,
        amount: amount ? Number(amount.new) : rec.amount,
        portfolioId: pf ? String(pf.new) : rec.portfolio_id,
      }),
    )
  }
  return { allowed: results.every((r) => r.outcome !== 'deny'), results }
}

function applyEdits(plan: Plan, edits: EditInput[], by: string): void {
  const h = need(plan.household_id)
  for (const edit of edits) {
    const rec = plan.recommendations.find((r) => r.recommendation_id === edit.recommendation_id)
    if (!rec) continue
    if (edit.field === 'remove') {
      plan.recommendations = plan.recommendations.filter((r) => r !== rec)
      continue
    }
    if (edit.field === 'amount') rec.amount = Number(edit.new)
    if (edit.field === 'portfolio_id') {
      rec.portfolio_id = String(edit.new)
      rec.portfolio_name = portfolio(rec.portfolio_id)?.name ?? rec.portfolio_id
    }
    rec.edited_by = by
    rec.rule_results = decide(h, { kind: rec.kind, amount: rec.amount, portfolioId: rec.portfolio_id })
    if (rec.kind === 'invest_cash') rec.title = `Invest ${money(rec.amount)} in ${rec.portfolio_name}`
    if (rec.kind === 'reinvest_maturing_cd') rec.title = `Reinvest the maturing ${money(rec.amount)} deposit in ${rec.portfolio_name}`
  }
  if (plan.recommendations[0]) plan.headline = plan.recommendations[0].title
}

/**
 * The lane of the plan once the edits are applied. An edit can move a plan
 * into full review. It cannot move one out: the person editing is the person
 * approving, and may not lower their own bar. So the lane is the plan's own
 * lane, or full review when the edited plan needs one. It never goes down.
 *
 * No fast-lane household in the mock book has room to invest more than
 * $250,000, so the "into full review" half cannot be reached from the screens
 * in mock mode. The backend tests cover it on the real rules.
 */
function laneAfterEdits(plan: Plan, check: EditValidationResponse): Lane {
  const needsReview = check.results.some((r) => r.outcome === 'review') || plan.dropped_statements.length > 0
  return needsReview ? 'full_review' : plan.lane
}

const FULL_REVIEW_NOTE_MIN = 8

function draftIdsOf(plan: Plan): string[] {
  return [plan.draft_id, plan.invite_draft_id].filter((id): id is string => id != null)
}

/** Why the approval is not for the plan as stored, in the backend's words, or null when it is. */
function bindingProblem(plan: Plan, version: number | undefined, draftIds: string[] | undefined): string | null {
  if (version == null || draftIds == null) return 'The approval does not say which plan version and drafts were reviewed. Open the plan and approve it there.'
  if (version !== plan.version) return `This plan has changed since it was opened. Version ${version} was reviewed and the plan is now at version ${plan.version}. Open it again before approving.`
  if ([...draftIds].sort().join('|') !== draftIdsOf(plan).sort().join('|')) return 'The drafts of this plan are not the ones that were reviewed. Open the plan again before approving.'
  return null
}

function queueItem(plan: Plan): QueueItem {
  const h = need(plan.household_id)
  const insights = state.insights.filter((i) => i.household_id === h.id)
  const amounts = plan.recommendations.map((r) => r.amount).filter((a): a is number => a != null)
  return {
    plan_id: plan.plan_id,
    household_id: h.id,
    household_name: plan.household_name,
    city: h.profile.city,
    status: plan.status,
    lane: plan.lane,
    headline: plan.headline,
    why: insights[0]?.headline ?? 'Prepared on request',
    insight_kinds: [...new Set(insights.map((i) => i.kind))],
    score: h.score.score,
    amount: amounts.length ? Math.max(...amounts) : null,
    denials: plan.recommendations.reduce((sum, r) => sum + r.denied_attempts.length, 0),
    open_questions: plan.open_questions.length,
    created_at: plan.created_at,
    // The overnight job starts its runs with nobody named. A run a person started is a live run.
    live_run: state.runs.get(plan.run_id)?.started_by != null,
  }
}

/** Every plan of a household, newest first, as the household screen lists them. */
function plansOf(householdId: string): PlanSummary[] {
  return [...state.plans.values()]
    .map((stored) => stored.plan)
    .filter((plan) => plan.household_id === householdId)
    .sort((a, b) => b.created_at.localeCompare(a.created_at) || b.plan_id.localeCompare(a.plan_id))
    .map((plan) => ({
      plan_id: plan.plan_id,
      status: plan.status,
      lane: plan.lane,
      headline: plan.headline,
      version: plan.version,
      created_at: plan.created_at,
      decided_at: plan.approval?.created_at ?? null,
    }))
}

// The run every read for a screen is written under, as in the backend (agents/book.py).
const SCREEN_RUN_ID = 'screen-reads'

/** The audit trail as the backend's GET /api/audit answers: every filter is applied before the limit. */
export function searchAudit(events: AuditEvent[], query: AuditQuery = {}): AuditEvent[] {
  return events
    .filter(
      (e) =>
        (!query.actor || e.actor === query.actor) &&
        (!query.kind || e.kind === query.kind) &&
        (!query.householdId || e.household_id === query.householdId) &&
        (!query.planId || e.plan_id === query.planId) &&
        (query.screenReads !== false || !(e.run_id === SCREEN_RUN_ID && e.actor.startsWith('user:'))),
    )
    .sort((a, b) => b.event_id - a.event_id)
    .slice(0, query.limit ?? 200)
}

function auditFilters(): AuditFilters {
  return { actors: [...new Set(state.events.map((e) => e.actor))].sort(), kinds: [...new Set(state.events.map((e) => e.kind))].sort() }
}

function latestPlans(): Plan[] {
  return [...state.latest.values()].map((id) => state.plans.get(id)!.plan)
}

function metrics(): Metrics {
  const plans = latestPlans()
  const approvals = plans.map((p) => p.approval).filter((a): a is Approval => a?.decision === 'approved')
  const times = approvals.map((a) => a.review_seconds).sort((a, b) => a - b)
  return {
    households_in_book: HOUSEHOLDS.length,
    households_uncovered: HOUSEHOLDS.filter((h) => !h.spec.covered).length,
    plans_prepared: plans.length,
    awaiting_review: plans.filter((p) => p.status === 'ready').length,
    approved: approvals.length,
    median_review_seconds: times.length ? times[Math.floor(times.length / 2)]! : null,
    edit_rate: approvals.length ? approvals.filter((a) => a.edits.length > 0).length / approvals.length : null,
    policy_denials: state.events.filter((e) => ['recommendation.denied', 'tool.denied', 'edit.denied', 'approval.denied'].includes(e.kind)).length,
    statements_dropped: plans.reduce((sum, p) => sum + p.dropped_statements.length, 0),
  }
}

function runInfo(runId: string): RunInfo {
  const run = state.runs.get(runId)
  if (!run) throw new ApiError(404, `There is no run ${runId}.`)
  const { endsAt, ...info } = run
  const plan = info.plan_id ? state.plans.get(info.plan_id)?.plan : undefined
  if (plan?.approval) return { ...info, status: 'completed', finished_at: plan.approval.created_at }
  return { ...info, status: Date.now() < endsAt ? 'running' : 'waiting_approval' }
}

export const mockApi: Api = {
  status: () =>
    reply(() => ({ model: SCRIPTED, live_runs_available: false, as_of_date: AS_OF, bank_name: BANK, user: user() })),

  metrics: () => reply(metrics),

  queue: () => reply(() => latestPlans().map(queueItem).sort((a, b) => b.score - a.score), 260),

  plan: (planId) => reply(() => detail(planId), 240),

  reviewOpened: (planId) =>
    reply(() => {
      const { plan } = stored(planId)
      const key = `${planId}|${currentUserId()}`
      if (!state.reviewOpened.has(key)) {
        state.reviewOpened.add(key)
        record({ run_id: plan.run_id, plan_id: planId, household_id: plan.household_id, actor: `user:${currentUserId()}`, kind: 'review.opened', payload: { user_name: user().name } })
      }
      return { ok: true }
    }, 60),

  validateEdits: (planId, body) =>
    reply(() => {
      const { plan } = stored(planId)
      const response = checkEdits(plan, body.edits ?? [])
      if (!response.allowed) {
        const denial = response.results.find((r) => r.outcome === 'deny')!
        record({ run_id: plan.run_id, plan_id: planId, household_id: plan.household_id, actor: 'system:policy', kind: 'edit.denied', payload: { rule_id: denial.rule_id, rule_version: denial.rule_version, rulebook_version: RULEBOOK_VERSION, message: denial.message, user_id: user().user_id, user_name: user().name, edits: body.edits, results: response.results }, duration_ms: 18 })
      }
      return response
    }, 220),

  // The same order of checks as the backend's release step. Nothing is saved until all pass.
  approve: (planId, body) =>
    reply(() => {
      const { plan } = stored(planId)
      const edits = body.edits ?? []
      const openedRefs = body.opened_refs ?? []
      const base = { run_id: plan.run_id, plan_id: planId, household_id: plan.household_id }
      const denied = (reason: string, message: string, result?: RuleResult) =>
        record({ ...base, actor: 'system:policy', kind: 'approval.denied', payload: { reason, rule_id: result?.rule_id ?? null, rule_version: result?.rule_version ?? null, rulebook_version: result ? RULEBOOK_VERSION : null, message, user_id: user().user_id, user_name: user().name, user_role: user().role, result: result ?? null } })

      // 1. Can this plan be approved at all?
      if (plan.status !== 'ready') throw new ApiError(409, 'This plan cannot be approved.')
      // 2. Is the approval for the plan as stored, the one that was on screen?
      const stale = bindingProblem(plan, body.plan_version, body.draft_ids)
      if (stale) {
        denied('stale', stale)
        throw new ApiError(409, stale, { detail: stale })
      }
      // 3. The policy again, on every recommendation, with the edits applied.
      const check = checkEdits(plan, edits, true)
      if (!check.allowed) throw new ApiError(409, 'An edit was refused by policy.', { detail: 'An edit was refused by policy.', ...check })
      // 4. The lane of the edited plan, then rule R8: who may approve a plan in that lane.
      const lane = laneAfterEdits(plan, check)
      const allowed = approverResult(planId, lane, user())
      if (allowed.outcome === 'deny') {
        const message = lane !== plan.lane ? `With these edits the plan needs a full review. ${allowed.message}` : allowed.message
        denied('forbidden', message, allowed)
        throw new ApiError(403, message, { detail: message, allowed: false, results: [allowed] })
      }
      // 5. Full review needs a note from the approver.
      if (lane === 'full_review' && (body.reason ?? '').trim().length < FULL_REVIEW_NOTE_MIN) {
        throw new ApiError(409, 'A plan in full review needs an approval note of a few words.')
      }

      const reviewedDrafts = draftIdsOf(plan)
      applyEdits(plan, edits, currentUserId())
      if (lane !== plan.lane) {
        plan.lane = lane
        plan.lane_reasons = [...check.results.filter((r) => r.outcome === 'review').map((r) => r.message), ...(plan.dropped_statements.length ? [droppedReason(plan.dropped_statements.length)] : [])]
      }
      const now = new Date().toISOString()
      plan.approval = {
        approval_id: `APR-${plan.plan_id.slice(5)}`,
        plan_id: planId,
        version: plan.version,
        approver: user(),
        decision: 'approved',
        reason: body.reason ?? null,
        review_seconds: body.review_seconds ?? 0,
        edits: edits.map((e) => ({ ...e, old: e.old ?? null, new: e.new ?? null })),
        reviewed_version: body.plan_version,
        reviewed_draft_ids: reviewedDrafts,
        rule_results: [allowed],
        rulebook_version: RULEBOOK_VERSION,
        created_at: now,
      }
      plan.status = 'released'
      plan.updated_at = now
      record({
        ...base,
        actor: `user:${currentUserId()}`,
        kind: 'approval.recorded',
        payload: { approval_id: plan.approval.approval_id, approver_id: user().user_id, approver_name: user().name, approver_role: user().role, decision: 'approved', version: plan.version, reviewed_version: body.plan_version, reviewed_draft_ids: reviewedDrafts, lane: plan.lane, review_seconds: body.review_seconds ?? 0, edits: edits.length, reason: body.reason ?? null, opened_refs: openedRefs.length, rule_id: allowed.rule_id, rule_version: allowed.rule_version, rulebook_version: RULEBOOK_VERSION },
      })
      for (const id of [plan.draft_id, plan.invite_draft_id]) {
        const draft = id ? state.drafts.get(id) : undefined
        if (!draft) continue
        if (draft.kind === 'plan') draft.body_markdown = planDocument(plan)
        draft.status = 'released'
        draft.released_at = now
        draft.released_by = currentUserId()
        record({ ...base, actor: 'system:release', kind: 'draft.released', payload: { draft_id: draft.draft_id, kind: draft.kind }, duration_ms: 140 })
      }
      record({ ...base, actor: 'system:release', kind: 'run.completed' })
      return detail(planId)
    }, 420),

  reject: (planId, body) =>
    reply(() => {
      const { plan } = stored(planId)
      const now = new Date().toISOString()
      plan.approval = {
        approval_id: `APR-${plan.plan_id.slice(5)}`,
        plan_id: planId,
        version: plan.version,
        approver: user(),
        decision: 'rejected',
        reason: body.reason,
        review_seconds: body.review_seconds ?? 0,
        edits: [],
        reviewed_version: null,
        reviewed_draft_ids: [],
        rule_results: [],
        rulebook_version: null,
        created_at: now,
      }
      plan.status = 'rejected'
      plan.updated_at = now
      const base = { run_id: plan.run_id, plan_id: planId, household_id: plan.household_id }
      record({ ...base, actor: `user:${currentUserId()}`, kind: 'approval.recorded', payload: { approver_name: user().name, decision: 'rejected', reason: body.reason, review_seconds: body.review_seconds } })
      record({ ...base, actor: 'system:release', kind: 'run.completed' })
      return detail(planId)
    }, 320),

  planAudit: (planId) => reply(() => state.events.filter((e) => e.plan_id === planId).sort((a, b) => a.event_id - b.event_id)),

  planDraft: (planId, kind = 'plan') =>
    reply(() => {
      const { plan } = stored(planId)
      const id = kind === 'meeting_invite' ? plan.invite_draft_id : plan.draft_id
      const draft = id ? state.drafts.get(id) : undefined
      if (!draft) throw new ApiError(404, kind === 'meeting_invite' ? 'This plan has no meeting invitation draft.' : 'This plan has no document yet.')
      return draft
    }),

  startRun: (householdId) =>
    reply(() => {
      const h = need(householdId)
      // A second run makes a new plan, PLAN-<n>-2, with its own version 1. The earlier plan is kept.
      const version = (state.runsFor.get(h.id) ?? 0) + 1
      const room = h.facts.maxInvest
      const spec: PlanSpec = PLAN_SPECS.find((p) => p.n === h.spec.n) ?? {
        n: h.spec.n,
        amount: room >= 20000 ? Math.floor((room * 0.95) / 5000) * 5000 : room,
        portfolio: { conservative: 'MP-CON', balanced: 'MP-BAL', growth: 'MP-GRO' }[h.spec.risk],
      }
      const run = store(state, h, spec, version, new Date().toISOString(), 'running', currentUserId())
      return runInfo(run.run_id)
    }, 300),

  run: (runId) => reply(() => runInfo(runId), 80),

  runEvents(runId: string, _replay: boolean, handlers: RunStreamHandlers) {
    const events = state.events.filter((e) => e.run_id === runId).sort((a, b) => a.event_id - b.event_id)
    let timer: ReturnType<typeof setTimeout> | undefined
    let i = 0
    const next = () => {
      const event = events[i]
      if (!event) {
        handlers.onDone()
        return
      }
      handlers.onEvent(structuredClone(event))
      i += 1
      const following = events[i]
      // Stored spacing, capped at 1.2 seconds, as the backend's replay does.
      const gap = following ? Math.min(1200, Math.max(60, new Date(following.ts).getTime() - new Date(event.ts).getTime())) : 300
      timer = setTimeout(next, gap)
    }
    if (events.length === 0) timer = setTimeout(() => handlers.onError(`There is no run ${runId}.`), 200)
    else timer = setTimeout(next, 350)
    return () => clearTimeout(timer)
  },

  households: (covered) =>
    reply(() =>
      HOUSEHOLDS.filter((h) => covered === undefined || h.spec.covered === covered).map((h) => ({
        household_id: h.id,
        name: h.profile.name,
        city: h.profile.city,
        segment: h.profile.segment,
        advisor_id: h.profile.advisor_id,
        covered: h.profile.covered,
        relationship_since: h.profile.relationship_since,
      })),
    ),

  household: (householdId) =>
    reply(() => {
      const h = need(householdId)
      return {
        profile: h.profile,
        accounts: h.accounts,
        cash_flow: h.cashFlow,
        score: h.score,
        insights: state.insights.filter((i) => i.household_id === h.id),
        plan_id: state.latest.get(h.id) ?? null,
        plans: plansOf(h.id),
      }
    }, 220),

  insights: () => reply(() => [...state.insights].sort((a, b) => b.score - a.score), 240),

  ask: (body) =>
    reply(() => {
      const plan = body.plan_id ? state.plans.get(body.plan_id)?.plan : undefined
      const h = household(body.household_id ?? plan?.household_id ?? '')
      const own = plan ?? (h && state.latest.get(h.id) ? state.plans.get(state.latest.get(h.id)!)?.plan : undefined)
      const built = answer(body.question, h, own, latestPlans(), own ? state.plans.get(own.plan_id)?.evidence : undefined)
      state.asked += 1
      const runId = `RUN-ASK-${state.asked}`
      record({ run_id: runId, plan_id: own?.plan_id ?? null, household_id: h?.id ?? null, actor: 'agent:ask', kind: 'ask.answered', payload: { question: body.question, citations: built.citations.length }, duration_ms: 640 })
      return {
        answer_id: `ANS-${state.asked}`,
        thread_id: body.thread_id ?? `THR-${state.asked}`,
        run_id: runId,
        question: body.question,
        answer_markdown: built.markdown,
        citations: built.citations,
        follow_ups: built.followUps,
        model: SCRIPTED,
        created_at: new Date().toISOString(),
        tools_used: built.toolsUsed,
        tools_found: built.toolsFound,
      }
    }, 700),

  askSuggestions: ({ householdId, planId }) =>
    reply(() => {
      const plan = planId ? state.plans.get(planId)?.plan : undefined
      return suggestions(household(householdId ?? plan?.household_id ?? ''))
    }, 80),

  audit: (query) => reply(() => searchAudit(state.events, query), 260),

  auditFilters: () => reply(auditFilters, 80),

  controls: () => reply(() => CONTROLS),
}

/** Tests start from the seeded overnight state. The app has no reset: reload the page. */
export function resetMock(): void {
  state = seed()
}
