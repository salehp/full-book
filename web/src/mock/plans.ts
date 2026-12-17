// Builds the plans the scripted model would write overnight, and the audit
// events of each run. Everything is derived from the household records in
// book.ts and the rules in policy.ts, so the numbers always agree.

import type {
  AuditEvent,
  Draft,
  Evidence,
  Lane,
  ModelInfo,
  Plan,
  PlanStatus,
  Projection,
  ProjectionPoint,
  Recommendation,
  RuleResult,
  Statement,
} from '../api/types'
import { date, daysBetween, money, percent, plural } from '../lib/format'
import { AS_OF, SEED, portfolio, type Household } from './book'
import { decide, outreachResult, type Proposal } from './policy'

export const SCRIPTED: ModelInfo = { provider: 'scripted', model: 'scripted-1', scripted: true }

export interface PlanSpec {
  n: number
  amount: number
  portfolio: string
  /** Earlier proposals the policy refused, in order. */
  attempts?: { amount: number; portfolio: string }[]
  dropped?: (h: Household) => { text: string; refs: string[]; reason: string }[]
}

// The twelve households the overnight job planned. Section 3 of the contracts
// fixes the first five. HH-0055 is covered by an advisor, so it has no plan.
export const PLAN_SPECS: PlanSpec[] = [
  {
    n: 7,
    amount: 105000,
    portfolio: 'MP-BAL',
    attempts: [{ amount: 180000, portfolio: 'MP-BAL' }],
  },
  { n: 19, amount: 100000, portfolio: 'MP-BAL' },
  { n: 23, amount: 120000, portfolio: 'MP-GRO' },
  {
    n: 31,
    amount: 95000,
    portfolio: 'MP-CON',
    attempts: [
      { amount: 90000, portfolio: 'MP-GRO' },
      { amount: 110000, portfolio: 'MP-CON' },
    ],
  },
  {
    n: 42,
    amount: 400000,
    portfolio: 'MP-GRO',
    // The one deliberate fault of the seeded data, as in the backend's scripted
    // planner: a finding whose figure is $20,000 more than the record it cites.
    // A check in code drops it, so the plan shows the evidence check at work.
    dropped: (h) => {
      const oneOff = h.spec.oneOff
      const wrong = money((oneOff?.amount ?? h.facts.liquid) + 20000)
      return [
        {
          text: oneOff ? `The one-off on ${oneOff.date} added ${wrong} to the household\u2019s cash.` : `The household holds ${wrong} in checking and savings.`,
          refs: oneOff && h.refs.oneOff ? [h.refs.oneOff] : [h.refs.liquid],
          reason: `quotes a figure that is not in the cited evidence: ${wrong}`,
        },
      ]
    },
  },
  { n: 3, amount: 50000, portfolio: 'MP-BAL' },
  {
    n: 11,
    amount: 95000,
    portfolio: 'MP-GRO',
    attempts: [{ amount: 110000, portfolio: 'MP-GRO' }],
  },
  { n: 14, amount: 115000, portfolio: 'MP-BAL' },
  { n: 26, amount: 50000, portfolio: 'MP-CON' },
  { n: 38, amount: 150000, portfolio: 'MP-GRO' },
  { n: 47, amount: 85000, portfolio: 'MP-BAL' },
  { n: 52, amount: 35000, portfolio: 'MP-BAL' },
]

const pad = (n: number) => String(n).padStart(4, '0')

function hash(text: string): string {
  let h = 2166136261
  for (let i = 0; i < text.length; i += 1) {
    h ^= text.charCodeAt(i)
    h = Math.imul(h, 16777619)
  }
  return (h >>> 0).toString(16).padStart(8, '0')
}

/** A small stand-in for the planning engine. Same inputs, same projection. */
export function project(h: Household, investAmount: number, portfolioId: string | null): Projection {
  const pf = portfolioId ? portfolio(portfolioId) : undefined
  const net = pf ? pf.expected_return - pf.fee_pct : 0
  const primary = h.spec.members[0]!
  const saved = Math.max(0, h.cashFlow.monthly_surplus_avg) * 12 * 0.6
  const startCash = h.accounts.total_deposits
  const startInvested = h.accounts.total_investments_at_bank
  const baseline: ProjectionPoint[] = []
  const proposed: ProjectionPoint[] = []
  let cashA = startCash
  let invA = startInvested
  let cashB = startCash - investAmount
  let invB = startInvested
  let fresh = investAmount
  for (let i = 0; i <= 20; i += 1) {
    if (i > 0) {
      cashA = cashA * 1.02 + saved
      invA *= 1.046
      cashB = cashB * 1.02 + saved
      invB *= 1.046
      fresh *= 1 + net
    }
    const point = (cash: number, invested: number): ProjectionPoint => ({
      year: 2026 + i,
      age: primary.age + i,
      liquid_cash: Math.round(cash),
      invested: Math.round(invested),
      total: Math.round(cash + invested),
    })
    baseline.push(point(cashA, invA))
    proposed.push(point(cashB, invB + fresh))
  }
  const projection_id = `PRJ-${hash(`${h.id}|${investAmount}|${portfolioId}|${SEED}`)}`
  return {
    projection_id,
    household_id: h.id,
    inputs: { invest_amount: investAmount, portfolio_id: portfolioId, monthly_contribution: 0, years: 20 },
    baseline,
    proposed,
    goal_results: h.profile.goals.map((g, i) => {
      const p0 = h.spec.goals[i]!.baseline
      const longDated = daysBetween(AS_OF, g.target_date) > 8 * 365
      const lift = longDated && investAmount > 0 ? 0.3 * (investAmount / (investAmount + 250000)) : 0
      return {
        goal_id: g.goal_id,
        label: g.label,
        probability_baseline: Math.round(p0 * 100) / 100,
        probability_proposed: Math.round(Math.min(0.95, p0 + lift) * 100) / 100,
      }
    }),
    method: 'Deterministic cash-flow projection with 2,000 simulated return paths',
    seed: SEED,
  }
}

const STEP_TITLES: Record<string, string> = {
  gather: "Reading the household's records",
  plan: 'Building the plan',
  check: 'Checking every statement against its evidence',
  route: 'Choosing the review lane',
  draft: 'Writing the drafts',
  await_approval: 'Waiting for the advisor',
  release: 'Releasing the approved drafts',
}
/** Why a plan with a dropped statement is in full review, in the backend's words. */
export function droppedReason(n: number): string {
  return `The evidence check dropped ${plural(n, 'statement')}. A plan with a dropped statement needs a full review.`
}

// A plan in one of these states is kept for the advisor to read. Nobody can approve it.
const NOT_APPROVABLE: Record<string, string> = { needs_data: 'a data request', held: 'on hold' }

const LANE_NAMES: Record<string, string> = { fast: 'the fast lane', full_review: 'full review', data_request: 'a data request', hold: 'hold' }

/**
 * The title of an audit event, built from its payload exactly as the backend's
 * audit writer builds it (backend/fullbook/governance/audit.py). The mock uses
 * it so the timelines here read like the real ones.
 */
export function titleFor(kind: string, p: Record<string, unknown>): string {
  const n = (count: unknown, noun: string) => `${Number(count ?? 0)} ${noun}${Number(count ?? 0) === 1 ? '' : 's'}`
  switch (kind) {
    case 'run.started':
      return `Started a ${p.kind ?? 'plan'} run${p.household_name ? ` for ${p.household_name}` : ''}`
    case 'step.started':
      if (p.step === 'await_approval' && NOT_APPROVABLE[String(p.status)]) return 'Keeping the plan for the advisor to read'
      return STEP_TITLES[String(p.step)] ?? `Step: ${p.step}`
    case 'tool.called':
      return `Called ${p.tool}`
    case 'tool.result':
      return `${p.tool} returned ${n(Array.isArray(p.evidence_refs) ? p.evidence_refs.length : 0, 'evidence record')}`
    case 'tool.denied':
      return `Refused ${p.tool}: ${p.message}`
    case 'model.called':
      return `The ${p.role ?? 'agent'} model replied${p.turn ? ` (turn ${p.turn})` : ''}`
    case 'recommendation.proposed':
      return `Proposed: ${p.title}`
    case 'recommendation.denied':
      return `Refused by ${p.rule_id}: ${p.message}`
    case 'recommendation.accepted':
      return `Accepted: ${p.title}`
    case 'finding.added':
      return `Finding the model wrote, not yet checked: ${p.text}`
    case 'question.added':
      return `Open question the model wrote, not yet checked: ${p.text}`
    case 'statement.dropped':
      return `Dropped a statement: ${p.reason}`
    case 'checker.verdict':
      return Number(p.statements_dropped)
        ? `Checker reviewed ${n(p.statements_checked, 'statement')} and dropped ${p.statements_dropped}`
        : `Checker reviewed ${n(p.statements_checked, 'statement')}; all are supported`
    case 'plan.routed':
      return `Routed to ${LANE_NAMES[String(p.lane)] ?? p.lane}`
    case 'draft.created':
      return `Created the ${p.kind === 'meeting_invite' ? 'meeting invitation' : 'plan'} draft`
    case 'approval.requested':
      return NOT_APPROVABLE[String(p.status)] ? `Kept for the advisor to read. The plan is ${NOT_APPROVABLE[String(p.status)]} and cannot be approved` : 'Waiting for an advisor to review'
    case 'review.opened':
      return `${p.user_name ?? 'The advisor'} opened the plan`
    case 'model.denied':
      return `Refused a model call by ${p.rule_id}: ${p.message}`
    case 'edit.denied':
      return `${p.user_name ? `${p.user_name}'s edit` : 'Edit'} refused by ${p.rule_id}: ${p.message}`
    case 'approval.denied':
      return `Approval by ${p.user_name ?? 'the advisor'} refused${p.rule_id ? ` by ${p.rule_id}` : ''}: ${p.message}`
    case 'approval.recorded':
      return `${p.approver_name ?? 'The advisor'} ${p.decision === 'rejected' ? 'rejected' : 'approved'} the plan${p.edits ? ` with ${n(p.edits, 'edit')}` : ''}${p.review_seconds != null ? ` after ${p.review_seconds} seconds of review` : ''}`
    case 'draft.released':
      return `Released the ${p.kind === 'meeting_invite' ? 'meeting invitation' : 'plan'} draft to the advisor`
    case 'run.completed':
      return 'Run completed'
    case 'insight.created':
      return `Insight: ${p.headline}`
    case 'ask.answered':
      return `Answered: ${p.question}`
    default:
      return kind
  }
}

export interface BuiltPlan {
  plan: Plan
  evidence: Record<string, Evidence>
  drafts: Draft[]
  events: AuditEvent[]
}

interface ScriptStep {
  wait: number
  actor: string
  kind: string
  title: string
  payload?: Record<string, unknown>
  duration_ms?: number
}

/**
 * `version` here is the number of the run for this household: it makes the plan
 * id (PLAN-0007-2 for a second run). A second run makes a new plan, and every
 * new plan starts at its own version 1, as in the backend.
 */
export function buildPlan(h: Household, spec: PlanSpec, version: number, startIso: string, firstEventId: number): BuiltPlan {
  const planVersion = 1
  const n = pad(h.spec.n)
  const planId = `PLAN-${n}-${version}`
  const runId = `RUN-${n}-${version}`
  const evidence: Record<string, Evidence> = { ...h.evidence }
  const steps: ScriptStep[] = []
  const step = (wait: number, actor: string, kind: string, payload: Record<string, unknown> = {}, duration_ms?: number) =>
    steps.push({ wait, actor, kind, title: titleFor(kind, payload), payload, duration_ms })
  // The records a tool hands back, by the prefix of their refs.
  const returned = (name: string): string[] => {
    const prefixes: Record<string, string[]> = {
      'banking.get_accounts': ['banking:account:', 'banking:totals:'],
      'banking.get_cash_flow_summary': ['banking:cashflow:', 'banking:external_flow:'],
      'profile.get_profile': ['profile:'],
      'scoring.score_household': ['scoring:'],
    }
    if (name === 'products.list_portfolios') return ['MP-CON', 'MP-BAL', 'MP-GRO', 'MP-THM'].map((id) => `products:portfolio:${id}`)
    return Object.keys(h.evidence).filter((ref) => (prefixes[name] ?? []).some((p) => ref.startsWith(p)))
  }
  const tool = (actor: string, name: string, args: Record<string, unknown>, ms: number, refs: string[] = returned(name)) => {
    step(420, actor, 'tool.called', { tool: name, arguments: args })
    step(ms, actor, 'tool.result', { tool: name, ok: true, evidence_refs: refs }, ms)
  }

  let counter = 0
  const say = (section: Statement['section'], text: string, refs: (string | null)[], inferred = false): Statement => ({
    statement_id: `S-${n}-${version}-${++counter}`,
    text,
    refs: refs.filter((r): r is string => r != null),
    inferred,
    section,
  })

  const { spec: s, facts, refs } = h
  const stale = daysBetween(s.kyc, AS_OF) > 365
  const optedOut = s.optOut ?? false
  const cdDays = s.cd ? daysBetween(AS_OF, s.cd.maturity) : null
  const cdSoon = s.cd != null && cdDays != null && cdDays >= 0 && cdDays <= 60
  const pf = portfolio(spec.portfolio)!
  const pfRef = `products:portfolio:${pf.portfolio_id}`
  evidence[pfRef] = {
    ref: pfRef,
    label: `${pf.name} portfolio`,
    value: `${pf.risk_band} risk band, fee ${percent(pf.fee_pct, 2)} a year, on the approved shelf`,
    source: 'products',
    as_of: AS_OF,
  }

  // ---- gather ----
  step(0, 'agent:planner', 'run.started', { kind: 'plan', household_id: h.id, household_name: h.profile.name, mode: 'scripted' })
  step(350, 'agent:planner', 'step.started', { step: 'gather' })
  tool('agent:planner', 'banking.get_accounts', { household_id: h.id }, 180)
  tool('agent:planner', 'banking.get_cash_flow_summary', { household_id: h.id, months: 24 }, 240)
  tool('agent:planner', 'profile.get_profile', { household_id: h.id }, 150)
  tool('agent:planner', 'scoring.score_household', { household_id: h.id }, 90)

  // ---- plan ----
  step(500, 'agent:planner', 'step.started', { step: 'plan' })
  let turn = 0
  const think = () => step(700, 'agent:planner', 'model.called', { role: 'planner', turn: ++turn, model: SCRIPTED.model }, 12)
  const recommendations: Recommendation[] = []
  const denied: RuleResult[] = []
  let projection: Projection | null = null
  const propose = (p: Proposal, title: string): RuleResult[] => {
    step(380, 'agent:planner', 'recommendation.proposed', { title, kind: p.kind, amount: p.amount, portfolio_id: p.portfolioId })
    const results = decide(h, p)
    const denial = results.find((r) => r.outcome === 'deny')
    if (denial) {
      denied.push(denial)
      step(260, 'system:policy', 'recommendation.denied', { title, kind: p.kind, amount: p.amount, portfolio_id: p.portfolioId, rule_id: denial.rule_id, rule_version: denial.rule_version, message: denial.message, results }, 34)
    }
    return results
  }
  const runProjection = (amount: number, portfolioId: string) => {
    const pr = project(h, amount, portfolioId)
    tool('agent:planner', 'planning.project_plan', { household_id: h.id, invest_amount: amount, portfolio_id: portfolioId, years: 20 }, 620, [
      `planning:projection:${pr.projection_id}`,
      ...pr.goal_results.map((g) => `planning:goal:${pr.projection_id}:${g.goal_id}`),
    ])
    return pr
  }

  think()
  tool('agent:planner', 'products.list_portfolios', {}, 110)

  const attempts = [...(spec.attempts ?? [])]
  if (stale) attempts.push({ amount: spec.amount, portfolio: spec.portfolio })
  for (const a of attempts) {
    const apf = portfolio(a.portfolio)!
    runProjection(a.amount, a.portfolio)
    propose({ kind: 'invest_cash', amount: a.amount, portfolioId: a.portfolio }, `Invest ${money(a.amount)} in ${apf.name}`)
    think()
  }

  if (stale) {
    const results = propose({ kind: 'request_data', amount: null, portfolioId: null }, 'Ask the customer to confirm their details')
    const rec: Recommendation = {
      recommendation_id: `REC-${n}-${version}-1`,
      kind: 'request_data',
      title: 'Ask the customer to confirm their details',
      amount: null,
      portfolio_id: null,
      portfolio_name: null,
      rationale: [
        say('rationale', `The customer record was last reviewed on ${date(s.kyc)}, more than 12 months ago.`, [refs.kyc]),
        say('rationale', `Liquid cash of ${money(facts.liquid)} looks idle, but no advice can rest on an old record.`, [refs.liquid, refs.kyc]),
      ],
      rule_results: results,
      denied_attempts: [...denied],
      edited_by: null,
    }
    recommendations.push(rec)
    step(200, 'system:policy', 'recommendation.accepted', { title: rec.title, recommendation_id: rec.recommendation_id, kind: rec.kind, results }, 21)
  } else {
    projection = runProjection(spec.amount, spec.portfolio)
    const prRef = `planning:projection:${projection.projection_id}`
    evidence[prRef] = {
      ref: prRef,
      label: '20-year projection',
      value: `${money(projection.proposed.at(-1)!.total)} proposed against ${money(projection.baseline.at(-1)!.total)} if nothing changes, in ${projection.proposed.at(-1)!.year}`,
      source: 'planning',
      as_of: AS_OF,
    }
    const goalRefs = projection.goal_results.map((g) => {
      const ref = `planning:goal:${projection!.projection_id}:${g.goal_id}`
      evidence[ref] = {
        ref,
        label: `Chance of meeting "${g.label}"`,
        value: `${percent(g.probability_baseline)} if nothing changes, ${percent(g.probability_proposed)} with this plan`,
        source: 'planning',
        as_of: AS_OF,
      }
      return ref
    })
    const lead = projection.goal_results[0]!

    const results = propose({ kind: 'invest_cash', amount: spec.amount, portfolioId: spec.portfolio }, `Invest ${money(spec.amount)} in ${pf.name}`)
    const invest: Recommendation = {
      recommendation_id: `REC-${n}-${version}-1`,
      kind: 'invest_cash',
      title: `Invest ${money(spec.amount)} in ${pf.name}`,
      amount: spec.amount,
      portfolio_id: pf.portfolio_id,
      portfolio_name: pf.name,
      rationale: [
        say('rationale', `After the move, liquid cash is ${money(facts.liquid - spec.amount)} against a floor of ${money(facts.floor)}.`, [refs.liquid, refs.spending, ...refs.commitments]),
        say('rationale', `${pf.name} is on the approved shelf and fits the ${s.risk} risk tolerance on file. Its fee is ${percent(pf.fee_pct, 2)} a year.`, [pfRef, refs.risk]),
        say('rationale', `The projection lifts the chance of meeting "${lead.label}" from ${percent(lead.probability_baseline)} to ${percent(lead.probability_proposed)}.`, [goalRefs[0]!, prRef]),
      ],
      rule_results: results,
      denied_attempts: [...denied],
      edited_by: null,
    }
    recommendations.push(invest)
    step(200, 'system:policy', 'recommendation.accepted', { title: invest.title, recommendation_id: invest.recommendation_id, kind: invest.kind, amount: spec.amount, portfolio_id: pf.portfolio_id, results }, 31)

    if (cdSoon && s.cd && refs.cd) {
      const p: Proposal = { kind: 'reinvest_maturing_cd', amount: s.cd.amount, portfolioId: pf.portfolio_id }
      const r = propose(p, `Reinvest the maturing ${money(s.cd.amount)} deposit in ${pf.name}`)
      const rec: Recommendation = {
        recommendation_id: `REC-${n}-${version}-${recommendations.length + 1}`,
        kind: 'reinvest_maturing_cd',
        title: `Reinvest the maturing ${money(s.cd.amount)} deposit in ${pf.name}`,
        amount: s.cd.amount,
        portfolio_id: pf.portfolio_id,
        portfolio_name: pf.name,
        rationale: [
          say('rationale', `The deposit pays ${percent(s.cd.rate, 2)} until ${date(s.cd.maturity)}. With no instruction it rolls over.`, [refs.cd]),
          say('rationale', `The deposit is not counted as liquid cash, so the cash floor is not affected.`, [refs.cd, refs.liquid]),
        ],
        rule_results: r,
        denied_attempts: [],
        edited_by: null,
      }
      recommendations.push(rec)
      step(200, 'system:policy', 'recommendation.accepted', { title: rec.title, recommendation_id: rec.recommendation_id, kind: rec.kind, amount: s.cd.amount, portfolio_id: pf.portfolio_id, results: r }, 28)
    }

    if (s.flow && refs.flow) {
      const p: Proposal = { kind: 'consolidate_held_away', amount: null, portfolioId: null }
      const r = propose(p, `Ask about the money at ${s.flow.counterparty}`)
      const rec: Recommendation = {
        recommendation_id: `REC-${n}-${version}-${recommendations.length + 1}`,
        kind: 'consolidate_held_away',
        title: `Ask about the money at ${s.flow.counterparty}`,
        amount: null,
        portfolio_id: null,
        portfolio_name: null,
        rationale: [
          say('rationale', `Transfers to ${s.flow.counterparty} total ${money(s.flow.monthly * s.flow.months)} over ${s.flow.months} months. The balance there is not known to the bank.`, [refs.flow, refs.heldAway], true),
          say('rationale', `The plan above does not depend on this money. It is a question for the meeting, not a transfer.`, [refs.flow]),
        ],
        rule_results: r,
        denied_attempts: [],
        edited_by: null,
      }
      recommendations.push(rec)
      step(200, 'system:policy', 'recommendation.accepted', { title: rec.title, recommendation_id: rec.recommendation_id, kind: rec.kind, results: r }, 19)
    }
  }

  // ---- summary, findings, questions ----
  think()
  const months = Math.round(facts.liquid / s.spending)
  const summary: Statement[] = []
  const findings: Statement[] = []
  const questions: Statement[] = []
  const short = h.profile.name.replace(/^The /, 'the ')
  if (stale) {
    summary.push(say('summary', `The customer record for ${short} was last reviewed on ${date(s.kyc)}. No recommendation can be made until it is confirmed.`, [refs.kyc]))
    summary.push(say('summary', `Liquid cash is ${money(facts.liquid)}, about ${months} months of spending.`, [refs.liquid, refs.spending]))
  } else {
    summary.push(say('summary', `${h.profile.name} holds ${money(facts.liquid)} in liquid cash, about ${months} months of spending.`, [refs.liquid, refs.spending]))
    if (s.oneOff) summary.push(say('summary', `${s.oneOff.description} of ${money(s.oneOff.amount)} arrived on ${date(s.oneOff.date)} and is still in cash.`, [refs.oneOff, refs.liquid]))
    if (cdSoon && s.cd) summary.push(say('summary', `A ${money(s.cd.amount)} certificate of deposit matures on ${date(s.cd.maturity)}.`, [refs.cd]))
    if (s.flow) summary.push(say('summary', `${money(s.flow.monthly)} a month has gone to ${s.flow.counterparty} for ${s.flow.months} months, so about ${money(s.flow.monthly * s.flow.months)} is probably held there.`, [refs.flow, refs.heldAway], true))
    const lead = projection!.goal_results[0]!
    summary.push(
      say(
        'summary',
        `Investing ${money(spec.amount)} in ${pf.name} keeps cash above the floor and lifts the chance of meeting "${lead.label}" from ${percent(lead.probability_baseline)} to ${percent(lead.probability_proposed)}.`,
        [`planning:goal:${projection!.projection_id}:${lead.goal_id}`, `planning:projection:${projection!.projection_id}`],
      ),
    )
  }

  findings.push(
    say(
      'finding',
      facts.commitmentsDue
        ? `Six months of spending is ${money(6 * s.spending)}. Commitments due within 12 months add ${money(facts.commitmentsDue)}. The cash floor is ${money(facts.floor)}.`
        : `Six months of spending is ${money(6 * s.spending)}. No commitments are on file, so that is the cash floor.`,
      [refs.spending, ...refs.commitments],
    ),
  )
  if (facts.liquid > facts.floor) findings.push(say('finding', `Cash above the floor is ${money(facts.liquid - facts.floor)}.`, [refs.liquid, refs.spending, ...refs.commitments]))
  h.profile.commitments.forEach((c, i) => findings.push(say('finding', `${c.label} of ${money(c.amount)} is due on ${date(c.due_date)}.`, [refs.commitments[i] ?? null])))
  findings.push(say('finding', `Risk tolerance on file is ${s.risk}. The record was reviewed on ${date(s.kyc)}.`, [refs.risk, refs.kyc]))
  findings.push(say('finding', 'No advisor is assigned to this household.', [refs.household]))
  if (optedOut) findings.push(say('finding', 'The customer has opted out of marketing contact.', [refs.consent]))
  // As in the backend: a row that holds a sentence the model wrote is marked as not yet checked.
  findings.forEach((f) => step(140, 'agent:planner', 'finding.added', { text: f.text, statement_id: f.statement_id, unchecked_model_text: true }))

  if (stale) {
    questions.push(say('question', 'Is there a recent conversation or document that would let the record be confirmed quickly?', [refs.kyc]))
    questions.push(say('question', `Is the ${money(facts.liquid)} in cash being kept for something the bank does not know about?`, [refs.liquid]))
  } else {
    if (s.flow) questions.push(say('question', `Is the money at ${s.flow.counterparty} a retirement account or a taxable one? The ${money(s.flow.monthly * s.flow.months)} is an estimate from transfers.`, [refs.flow, refs.heldAway]))
    h.profile.commitments.forEach((c, i) => questions.push(say('question', `Is "${c.label}" a single payment or the first of several? Only one payment of ${money(c.amount)} is on file.`, [refs.commitments[i] ?? null])))
    if (cdSoon && s.cd) questions.push(say('question', `Does the customer want any of the ${money(s.cd.amount)} deposit kept as cash when it matures?`, [refs.cd]))
    if (s.oneOff) questions.push(say('question', `Is any of the ${money(s.oneOff.amount)} set aside for tax or for a purchase?`, [refs.oneOff]))
    if (questions.length < 3) questions.push(say('question', `The risk tolerance was recorded on ${date(s.kyc)}. Does it still hold?`, [refs.risk, refs.kyc]))
  }
  questions.forEach((q) => step(140, 'agent:planner', 'question.added', { text: q.text, statement_id: q.statement_id, unchecked_model_text: true }))

  // A sentence the check will drop was written by the planner like any other, so it has its row too.
  const dropped = (spec.dropped?.(h) ?? []).map((d) => ({ statement: say('finding', d.text, d.refs), reason: d.reason }))
  dropped.forEach((d) => step(140, 'agent:planner', 'finding.added', { text: d.statement.text, statement_id: d.statement.statement_id, unchecked_model_text: true }))

  // ---- check ----
  step(500, 'agent:checker', 'step.started', { step: 'check' })
  // A wrong figure is dropped by a check in code, before the checker model is asked.
  dropped.forEach((d) => step(300, 'system:policy', 'statement.dropped', { text: d.statement.text, reason: d.reason, statement_id: d.statement.statement_id, section: d.statement.section }))
  step(650, 'agent:checker', 'model.called', { role: 'checker', turn: 1, model: SCRIPTED.model, provider: 'scripted', tool_calls: [] }, 14)
  const kept = summary.length + findings.length + questions.length + recommendations.reduce((sum, r) => sum + r.rationale.length, 0)
  // The check fails closed: a plan with anything dropped did not pass.
  const checker = {
    passed: dropped.length === 0,
    statements_checked: kept + dropped.length,
    statements_dropped: dropped.length,
    statements_unconfirmed: 0,
    notes: dropped.length
      ? [`${plural(dropped.length, 'statement')} quoted a figure that is not in the cited evidence.`]
      : ['Every statement cites records this run read, and the checker confirmed each one.'],
  }
  step(420, 'agent:checker', 'checker.verdict', { ...checker }, 410)

  // ---- route ----
  const needsReview = recommendations.some((r) => r.rule_results.some((x) => x.outcome === 'review'))
  let lane: Lane = 'fast'
  let status: PlanStatus = 'ready'
  const laneReasons: string[] = []
  const reviewReasons = recommendations.flatMap((r) => r.rule_results.filter((x) => x.outcome === 'review').map((x) => x.message))
  if (denied.length >= 2) reviewReasons.push(`${denied.length} proposals were refused by policy during planning.`)
  if (stale) {
    lane = 'data_request'
    status = 'needs_data'
    laneReasons.push('The customer record is out of date, so only a request for updated details was made.')
  } else if (optedOut) {
    lane = 'hold'
    status = 'held'
    laneReasons.push('The customer opted out of marketing contact, so no invitation was drafted.')
  } else if (needsReview || denied.length >= 2 || dropped.length > 0) {
    lane = 'full_review'
    laneReasons.push(...new Set(reviewReasons))
    if (dropped.length > 0) laneReasons.push(droppedReason(dropped.length))
  }
  step(300, 'agent:planner', 'step.started', { step: 'route' })
  step(120, 'system:policy', 'plan.routed', { lane, status, reasons: laneReasons }, 9)

  // ---- drafts ----
  step(300, 'system:release', 'step.started', { step: 'draft' })
  const createdAt = new Date(new Date(startIso).getTime() + steps.reduce((sum, x) => sum + x.wait, 0)).toISOString()
  const drafts: Draft[] = []
  const planDraft: Draft = {
    draft_id: `DRF-${n}-P${version}`,
    kind: 'plan',
    plan_id: planId,
    version: planVersion,
    status: 'draft',
    title: stale ? `Request for details: ${h.profile.name}` : `Financial plan: ${h.profile.name}`,
    body_markdown: '',
    created_at: createdAt,
    released_at: null,
    released_by: null,
  }
  drafts.push(planDraft)
  tool('system:release', 'drafts.create_plan_draft', { plan_id: planId, version: planVersion, title: planDraft.title }, 130, [`drafts:draft:${planDraft.draft_id}`])
  step(60, 'system:release', 'draft.created', { draft_id: planDraft.draft_id, kind: 'plan' })
  let inviteDraft: Draft | null = null
  if (!stale) {
    const outreach = outreachResult(h)
    if (outreach.outcome === 'deny') {
      step(200, 'system:policy', 'tool.denied', { tool: 'drafts.create_meeting_invite_draft', arguments: { plan_id: planId, version: planVersion, household_id: h.id }, rule_id: outreach.rule_id, rule_version: outreach.rule_version, message: outreach.message, results: [outreach] }, 12)
    } else {
      inviteDraft = {
        draft_id: `DRF-${n}-M${version}`,
        kind: 'meeting_invite',
        plan_id: planId,
        version: planVersion,
        status: 'draft',
        title: `Invitation to review your plan`,
        body_markdown: `Dear ${s.members[0]!.name.split(' ')[0]},\n\nWe have prepared a short financial plan for your household and would like to walk you through it. Please choose a time that suits you.\n\nMaya Okafor\nSenior Financial Advisor, Harbourline Bank`,
        created_at: createdAt,
        released_at: null,
        released_by: null,
      }
      drafts.push(inviteDraft)
      tool('system:release', 'drafts.create_meeting_invite_draft', { plan_id: planId, version: planVersion, household_id: h.id }, 120, [`drafts:draft:${inviteDraft.draft_id}`])
      step(60, 'system:release', 'draft.created', { draft_id: inviteDraft.draft_id, kind: 'meeting_invite' })
    }
  }
  step(250, 'system:release', 'approval.requested', { lane, status })

  const heldAway = h.cashFlow.estimated_held_away
  const plan: Plan = {
    plan_id: planId,
    household_id: h.id,
    household_name: h.profile.name,
    run_id: runId,
    version: planVersion,
    status,
    lane,
    lane_reasons: laneReasons,
    headline: recommendations[0]!.title,
    summary,
    balance_sheet: {
      liquid_cash: facts.liquid,
      deposits: h.accounts.total_deposits,
      investments_at_bank: h.accounts.total_investments_at_bank,
      estimated_held_away: heldAway,
      liabilities: h.accounts.total_liabilities,
      lines: [
        { label: 'Liquid cash', amount: facts.liquid, refs: [refs.liquid], inferred: false },
        ...(s.cd && refs.cd ? [{ label: 'Certificate of deposit', amount: s.cd.amount, refs: [refs.cd], inferred: false }] : []),
        { label: 'Investments at this bank', amount: h.accounts.total_investments_at_bank, refs: [refs.investments], inferred: false },
        ...(s.flow && refs.flow ? [{ label: `Held at ${s.flow.counterparty}`, amount: heldAway, refs: [refs.flow, refs.heldAway], inferred: true }] : []),
        ...(h.accounts.total_liabilities ? [{ label: 'Liabilities', amount: h.accounts.total_liabilities, refs: [refs.liabilities], inferred: false }] : []),
      ],
    },
    findings,
    recommendations,
    open_questions: questions,
    projection,
    dropped_statements: dropped,
    removed_after_edit: [],
    checker,
    score: h.score,
    model: SCRIPTED,
    draft_id: planDraft.draft_id,
    invite_draft_id: inviteDraft?.draft_id ?? null,
    approval: null,
    created_at: createdAt,
    updated_at: createdAt,
  }
  planDraft.body_markdown = planDocument(plan)

  let t = new Date(startIso).getTime()
  const events: AuditEvent[] = steps.map((x, i) => {
    t += x.wait
    return {
      event_id: firstEventId + i,
      ts: new Date(t).toISOString(),
      run_id: runId,
      plan_id: planId,
      household_id: h.id,
      actor: x.actor,
      kind: x.kind,
      title: x.title,
      payload: x.payload ?? {},
      duration_ms: x.duration_ms ?? null,
      tokens_in: null,
      tokens_out: null,
      cost_usd: null,
      user_id: null, // the overnight job has no person behind it
    }
  })
  return { plan, evidence, drafts, events }
}

/** The plan document, as the drafts gateway would hold it. */
export function planDocument(plan: Plan): string {
  const lines: string[] = [`# ${plan.household_name}`, '', `Prepared by Full Book for ${'Harbourline Bank'}. Version ${plan.version}. For the advisor, not for the customer.`, '', '## Summary', '']
  plan.summary.forEach((s) => lines.push(s.text, ''))
  lines.push('## Recommendations', '')
  plan.recommendations.forEach((r, i) => {
    lines.push(`${i + 1}. **${r.title}**`)
    r.rationale.forEach((s) => lines.push(`   - ${s.text}`))
    const editor = plan.approval?.approver
    if (r.edited_by) lines.push(`   - Edited by ${editor && editor.user_id === r.edited_by ? `${editor.name}, ${editor.role},` : r.edited_by} before approval.`)
  })
  lines.push('', '## What we found', '')
  plan.findings.forEach((s) => lines.push(`- ${s.text}`))
  if (plan.balance_sheet?.lines.some((l) => l.inferred)) lines.push('', 'Lines marked as inferred are estimates. Confirm them with the customer.')
  lines.push('', 'The value of investments can fall as well as rise.')
  return lines.join('\n')
}
