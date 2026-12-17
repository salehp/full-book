// Words for every enum and id a person might see. No screen prints a raw enum.

import type {
  AccountKind,
  InsightKind,
  Lane,
  PlanStatus,
  RecommendationKind,
  RiskBand,
  RuleOutcome,
  RuleResult,
} from '../api/types'
import { count, date, duration, money, plural, tidy } from './format'
import { portfolioName } from './shelf'

export const LANES: Lane[] = ['fast', 'full_review', 'data_request', 'hold']

export const laneLabel: Record<Lane, string> = {
  fast: 'Fast lane',
  full_review: 'Full review',
  data_request: 'Data request',
  hold: 'On hold',
}

export const laneMeaning: Record<Lane, string> = {
  fast: 'Every policy rule passed, first time or after one refusal. An advisor can approve.',
  full_review: 'Only a supervisor can approve: a large amount, two or more refusals, a vulnerable customer, or a statement the evidence check dropped.',
  data_request: 'The customer record is out of date. The agent drafted only a request for updated details. The plan cannot be approved.',
  hold: 'The customer has opted out of contact. The plan is kept, no invitation is drafted, and the plan cannot be approved.',
}

export const statusLabel: Record<PlanStatus, string> = {
  drafting: 'Being drafted',
  ready: 'Ready for review',
  needs_data: 'Needs data',
  held: 'On hold',
  approved: 'Approved',
  released: 'Released',
  rejected: 'Rejected',
  failed: 'Run failed',
}

export const insightKindLabel: Record<InsightKind, string> = {
  money_in_motion: 'Money in motion',
  maturing_deposit: 'Maturing deposit',
  idle_cash: 'Idle cash',
  stale_record: 'Stale record',
  life_event: 'Life event',
  upcoming_commitment: 'Upcoming commitment',
}

export const insightKindPlural: Record<InsightKind, string> = {
  money_in_motion: 'Money in motion',
  maturing_deposit: 'Maturing deposits',
  idle_cash: 'Idle cash',
  stale_record: 'Stale records',
  life_event: 'Life events',
  upcoming_commitment: 'Upcoming commitments',
}

export const insightKindMeaning: Record<InsightKind, string> = {
  money_in_motion: 'Regular transfers to an investment firm that is not this bank.',
  maturing_deposit: 'Certificates of deposit that mature in the next 60 days.',
  idle_cash: 'Cash well above six months of spending and known commitments.',
  stale_record: 'Customer records last reviewed more than 12 months ago.',
  life_event: 'A large one-off or a change in circumstances.',
  upcoming_commitment: 'A known large payment in the next 12 months.',
}

export function insightLabel(kind: string): string {
  return (insightKindLabel as Record<string, string>)[kind] ?? words(kind)
}

export const recommendationKindLabel: Record<RecommendationKind, string> = {
  invest_cash: 'Invest idle cash',
  reinvest_maturing_cd: 'Reinvest a maturing deposit',
  consolidate_held_away: 'Discuss money held elsewhere',
  request_data: 'Request up-to-date details',
  schedule_review: 'Schedule a review',
}

export const riskLabel: Record<RiskBand, string> = {
  conservative: 'Conservative',
  balanced: 'Balanced',
  growth: 'Growth',
}

export const accountKindLabel: Record<AccountKind, string> = {
  checking: 'Checking',
  savings: 'Savings',
  cd: 'Certificate of deposit',
  brokerage: 'Brokerage',
  retirement: 'Retirement',
  mortgage: 'Mortgage',
  credit_card: 'Credit card',
}

export const outcomeLabel: Record<RuleOutcome, string> = {
  allow: 'Passed',
  deny: 'Refused',
  review: 'Passed, needs full review',
}

const actorNames: Record<string, string> = {
  'agent:insight': 'Insight agent',
  'agent:planner': 'Planner agent',
  'agent:checker': 'Checker agent',
  'agent:ask': 'Ask agent',
  'system:policy': 'Policy check',
  'system:release': 'Release step',
  'user:advisor-1': 'Maya Okafor',
  'user:supervisor-1': 'Daniel Reyes',
  // The scope of a person, as the Controls screen lists it. There is no sign-in.
  user: 'A person using the app',
}

export function actorLabel(actor: string): string {
  return actorNames[actor] ?? words(actor.replace(/^(agent|system|user):/, ''))
}

export type ActorType = 'agent' | 'system' | 'person'

export function actorType(actor: string): ActorType {
  if (actor.startsWith('user:')) return 'person'
  if (actor.startsWith('system:')) return 'system'
  return 'agent'
}

const eventKinds: Record<string, string> = {
  'run.started': 'Run started',
  'step.started': 'Step started',
  'tool.called': 'Tool called',
  'tool.result': 'Tool result',
  'tool.denied': 'Tool call refused',
  'model.called': 'Model called',
  'model.denied': 'Model call refused',
  'recommendation.proposed': 'Recommendation proposed',
  'recommendation.denied': 'Recommendation refused',
  'recommendation.accepted': 'Recommendation accepted',
  'finding.added': 'Finding added',
  'question.added': 'Question added',
  'statement.dropped': 'Statement dropped',
  'checker.verdict': 'Checker verdict',
  'plan.routed': 'Plan routed',
  'draft.created': 'Draft created',
  'approval.requested': 'Approval requested',
  'review.opened': 'Review opened',
  'edit.denied': 'Edit refused',
  'approval.denied': 'Approval refused',
  'approval.recorded': 'Decision recorded',
  'draft.released': 'Draft released',
  'run.completed': 'Run completed',
  'run.failed': 'Run failed',
  'insight.created': 'Insight created',
  'ask.answered': 'Question answered',
}

export function eventKindLabel(kind: string): string {
  return eventKinds[kind] ?? words(kind.replace('.', ' '))
}

export const EVENT_KINDS = Object.keys(eventKinds)

const ruleNames: Record<string, string> = {
  'R1-record-fresh': 'record-freshness rule',
  'R2-shelf-and-suitability': 'shelf-and-suitability rule',
  'R3-cash-floor': 'cash-floor rule',
  'R4-no-outreach-if-opted-out': 'no-outreach rule',
  'R5-approval-token': 'approval-token rule',
  'R6-tool-scope': 'tool-scope rule',
  'R7-large-amount': 'large-amount rule',
  'R8-full-review-approver': 'full-review approver rule',
  'R9-amount-on-record': 'amount-on-record rule',
  'R10-run-budget': 'run-budget rule',
  'R11-tools-switched-off': 'kill-switch rule',
  'R12-run-binding': 'own-run rule',
  'R13-checked-before-draft': 'checked-before-draft rule',
}

export const RULE_IDS = Object.keys(ruleNames)

/** "R3-cash-floor" becomes "cash-floor rule". */
export function ruleName(ruleId: string): string {
  return ruleNames[ruleId] ?? `${ruleId.replace(/^R\d+-/, '')} rule`
}

/**
 * The app has no sign-in: two seeded people stand in for the advisor and the
 * supervisor. Text from the backend that says "signed-in" is shown without it.
 */
export function withoutSignIn(text: string): string {
  return text
    .replace(/\b(A|a) signed-in advisor or supervisor\b/g, (_, a: string) => `${a}n advisor or supervisor using the app`)
    .replace(/\bsigned-in (person|people)\b/g, '$1 using the app')
}

/** "Invest $180,000 in MP-BAL" becomes "Invest $180,000 in Balanced Growth". A person reads the name, never the id. */
export function namePortfolios(text: string): string {
  return text.replace(/\bMP-[A-Z]{3}\b/g, (id) => portfolioName(id))
}

const OPENERS = /^(This|The|That|These|It|A|An|No|Not|Too|There|Investing)\b/

function firstNumber(...values: unknown[]): number | undefined {
  return values.find((v): v is number => typeof v === 'number')
}

/**
 * The refusal as one plain sentence, as shown in the live run and the editor.
 * For the cash-floor rule the sentence is built from the rule's own numbers.
 * For other rules it is the rule's message.
 */
export function refusalSentence(result: RuleResult): string {
  const facts = result.facts ?? {}
  const after = firstNumber(facts.cash_after)
  const floor = firstNumber(facts.cash_floor, facts.floor)
  let body: string
  if (result.rule_id.startsWith('R3') && after != null && floor != null) {
    body = `this would leave ${money(after)} against a floor of ${money(floor)}.`
  } else {
    const message = tidy(result.message.trim())
    // Lower the first letter only for an ordinary opening word, never a name.
    const lowered = OPENERS.test(message) ? message.charAt(0).toLowerCase() + message.slice(1) : message
    body = /[.!?]$/.test(lowered) ? lowered : `${lowered}.`
  }
  const saysMost = /most (allowed|that can be invested)/i.test(body)
  const most = result.max_allowed != null && !saysMost ? ` Most allowed: ${money(result.max_allowed)}.` : ''
  return `Refused by the ${ruleName(result.rule_id)}: ${body}${most}`
}

const appliesTo: Record<string, string> = {
  invest_cash: 'investing idle cash',
  reinvest_maturing_cd: 'reinvesting a maturing deposit',
  consolidate_held_away: 'discussing money held elsewhere',
  request_data: 'a request for details',
  schedule_review: 'scheduling a review',
  create_meeting_invite: 'drafting a meeting invitation',
  release_draft: 'releasing a draft',
  call_tool: 'every tool call',
  approve_plan: 'approving a plan',
  spend_budget: 'every tool call and model call by an agent',
  bind_to_run: 'a tool call that names a household or a plan',
  create_draft: 'creating a draft',
}

/** What a rule applies to, in words. */
export function appliesToLabel(value: string): string {
  return appliesTo[value] ?? words(value).toLowerCase()
}

/** "liquid_cash" becomes "Liquid cash". */
export function words(key: string): string {
  const spaced = key
    .replace(/[_-]+/g, ' ')
    .replace(/\bkyc\b/, 'customer record')
    .trim()
  return spaced.charAt(0).toUpperCase() + spaced.slice(1)
}

const toolWords: Record<string, string> = {
  'banking.get_accounts': 'Read the accounts',
  'banking.get_cash_flow_summary': 'Read the cash flow',
  'banking.list_transactions': 'Read transactions',
  'profile.list_book': 'List the book',
  'profile.get_profile': 'Read the customer profile',
  'planning.project_plan': 'Run a projection',
  'products.list_portfolios': 'List the portfolios',
  'products.get_portfolio': 'Read a portfolio',
  'scoring.score_household': 'Score the household',
  'drafts.create_plan_draft': 'Create the plan draft',
  'drafts.create_meeting_invite_draft': 'Create the meeting invitation draft',
  'drafts.release_draft': 'Release a draft',
  'drafts.get_draft': 'Read a draft',
  // Tools that run inside the app, not on a gateway.
  'plan.propose_recommendation': 'Propose a recommendation',
  'plan.add_finding': 'Add a finding',
  'plan.add_open_question': 'Add an open question',
  'plan.finish': 'Finish the plan',
  'book.get_plan': 'Read the stored plan',
  'book.list_queue': 'List the queue',
  'book.list_insights': 'List the insights',
  'catalogue.find_tools': 'Look up tools',
  'catalogue.describe_tool': 'Read a tool description',
}

export const TOOL_NAMES = Object.keys(toolWords)

export function toolLabel(tool: string): string {
  return toolWords[tool] ?? words(tool.split('.').pop() ?? tool)
}

/** What a tool may change, as the catalogue declares it. */
export const effectLabel: Record<'read' | 'run' | 'write', string> = {
  read: 'Reads',
  run: 'Changes the run\u2019s working plan only',
  write: 'Writes a draft',
}

/** "Read the accounts, then run a projection": a list of tools in words, for a sentence. */
export function toolList(tools: string[]): string {
  const names = tools.map((t, i) => (i === 0 ? toolLabel(t) : toolLabel(t).charAt(0).toLowerCase() + toolLabel(t).slice(1)))
  if (names.length <= 1) return names.join('')
  return `${names.slice(0, -1).join(', ')} and ${names.at(-1)}`
}

const MONEY_KEY = /amount|cash|floor|spending|income|commitment|balance|allowed|limit|threshold|total|contribution|surplus|reserve|above|below/
// Counts are not money: months_of_spending, limit_days, and a bare "limit" (rows
// to read, or calls in the run budget). A window in the name is fine:
// commitments_due_12_months is still an amount.
const NOT_MONEY_KEY = /^limit$|^(months|days|years|count)_|(?<!\d)_(months|days|years|count|minutes)$/
const DATE_VALUE = /^\d{4}-\d{2}-\d{2}/
const RATE_KEY = /rate|pct|return|probability|volatility/

/** A fact or argument value in plain words: money as money, dates as dates. */
export function plainValue(key: string, value: unknown): string {
  if (value == null) return 'none'
  if (typeof value === 'boolean') return value ? 'yes' : 'no'
  if (typeof value === 'number') {
    if (RATE_KEY.test(key) && Math.abs(value) <= 1) return `${(value * 100).toFixed(2).replace(/\.?0+$/, '')}%`
    if (MONEY_KEY.test(key) && !NOT_MONEY_KEY.test(key)) return money(value)
    return Number.isInteger(value) ? count(value) : String(value)
  }
  if (typeof value === 'string') {
    if (DATE_VALUE.test(value)) return date(value.slice(0, 10))
    return value
  }
  if (Array.isArray(value)) return value.length ? value.map((v) => plainValue(key, v)).join('; ') : 'none'
  // A small record, such as one commitment: its values in order.
  return Object.entries(value as Record<string, unknown>)
    .map(([k, v]) => plainValue(k, v))
    .join(', ')
}

// ---- rule facts and rule parameters, as the Checks tab and the Controls screen show them ----

type Unit = 'money' | 'days' | 'months' | 'seconds'

// Every fact a rule records and every parameter a rule has, in plain words,
// with its unit. A key that is not here falls back to its own words.
const FACTS: Record<string, { label: string; unit?: Unit }> = {
  // The customer record (R1)
  kyc_reviewed_on: { label: 'Customer record reviewed on' },
  as_of_date: { label: 'Age counted to' },
  age_days: { label: 'Record age', unit: 'days' },
  max_age_days: { label: 'Oldest record allowed', unit: 'days' },
  // The amount (R9, R7)
  kind: { label: 'Kind' },
  amount: { label: 'Amount', unit: 'money' },
  counterparty: { label: 'Outside firm' },
  estimated_held_away: { label: 'Estimated held elsewhere', unit: 'money' },
  maturing_deposits: { label: 'Maturing deposits' },
  maturing_total: { label: 'Maturing deposits, total', unit: 'money' },
  maturity_window_days: { label: 'Deposits maturing within', unit: 'days' },
  review_above: { label: 'Full review above', unit: 'money' },
  // The portfolio (R2)
  portfolio_id: { label: 'Portfolio id' },
  portfolio_name: { label: 'Portfolio' },
  portfolio_risk_band: { label: 'Portfolio risk band' },
  risk_tolerance: { label: 'Risk tolerance on record' },
  on_shelf: { label: 'On the approved shelf' },
  min_investment: { label: 'Minimum investment', unit: 'money' },
  risk_order: { label: 'Risk bands, lowest first' },
  // The cash floor (R3)
  liquid_cash: { label: 'Liquid cash', unit: 'money' },
  monthly_spending: { label: 'Monthly spending', unit: 'money' },
  months_of_spending: { label: 'Spending kept in cash', unit: 'months' },
  spending_reserve: { label: 'Spending reserve', unit: 'money' },
  commitments_due: { label: 'Commitments due' },
  commitments_total: { label: 'Commitments, total', unit: 'money' },
  commitment_window_days: { label: 'Commitments counted within', unit: 'days' },
  round_down_to: { label: 'Rounded down to the nearest', unit: 'money' },
  cash_floor: { label: 'Cash floor', unit: 'money' },
  cash_after: { label: 'Cash left after investing', unit: 'money' },
  // Contact, approval and drafts (R4, R5, R8, R13)
  marketing_opt_out: { label: 'Opted out of contact' },
  token_lifetime_seconds: { label: 'Approval token lasts', unit: 'seconds' },
  approver: { label: 'Approved by' },
  approver_id: { label: 'Approver' },
  approver_role: { label: 'Approver role' },
  required_role: { label: 'Role needed' },
  approval_id: { label: 'Approval' },
  lane: { label: 'Lane' },
  plan_id: { label: 'Plan' },
  draft_id: { label: 'Draft' },
  version: { label: 'Plan version' },
  stored_version: { label: 'Stored plan version' },
  plan_found: { label: 'Plan is stored' },
  plan_checked: { label: 'Plan passed the evidence check' },
  // Tool calls and the run budget (R6, R10, R11, R12)
  agent: { label: 'Caller' },
  tool: { label: 'Tool' },
  what: { label: 'Counted' },
  used: { label: 'Used so far' },
  limit: { label: 'Limit' },
  max_tool_calls: { label: 'Tool calls in one run' },
  max_model_calls: { label: 'Model calls in one run' },
  agent_tools_enabled: { label: 'Agent tools switched on' },
  disabled_tools: { label: 'Tools switched off' },
  values: { label: 'Named in the call' },
}

// A value that is an id or an enum, by the key it sits under.
const FACT_WORDS: Record<string, (value: string) => string> = {
  kind: (v) => ((recommendationKindLabel as Record<string, string>)[v] ?? words(v)).toLowerCase(),
  lane: (v) => (laneLabel as Record<string, string>)[v] ?? words(v),
  agent: (v) => actorLabel(v),
  approver: (v) => actorLabel(`user:${v}`),
  approver_id: (v) => actorLabel(`user:${v}`),
  tool: (v) => toolLabel(v),
  what: (v) => `${words(v).toLowerCase()}s`,
}

const ENUM_VALUE = /^[a-z]+(_[a-z0-9]+)+$/

/** "age_days" becomes "Record age". */
export function factLabel(key: string): string {
  return FACTS[key]?.label ?? words(key)
}

/** A rule fact or a rule parameter with its unit: "160 days", "$10,000", "invest idle cash". Never a raw enum value. */
export function factValue(key: string, value: unknown): string {
  const unit = FACTS[key]?.unit
  if (typeof value === 'number' && unit) {
    if (unit === 'money') return money(value)
    if (unit === 'seconds') return duration(value * 1000)
    return plural(value, unit === 'days' ? 'day' : 'month')
  }
  if (typeof value === 'string') {
    const worded = FACT_WORDS[key]
    if (worded) return worded(value)
    if (ENUM_VALUE.test(value)) return words(value).toLowerCase()
  }
  if (Array.isArray(value)) return value.length ? value.map((v) => factValue(key, v)).join('; ') : 'none'
  // A small record, such as one commitment: its values in order.
  if (typeof value === 'object' && value !== null) {
    return Object.entries(value as Record<string, unknown>)
      .map(([k, v]) => factValue(k, v))
      .join(', ')
  }
  return plainValue(key, value)
}

// Arguments that only matter to the code: a key that stops a draft being written twice.
const HIDDEN_ARGS = new Set(['idempotency_key'])

const isSentence = (v: unknown): v is { text: string } => typeof v === 'object' && v !== null && typeof (v as { text?: unknown }).text === 'string'

function plainArg(key: string, value: unknown): string | null {
  if (value == null || value === '' || HIDDEN_ARGS.has(key)) return null
  // Record ids the model cites. The count is enough here: the plan shows the records.
  if (key === 'refs' && Array.isArray(value)) return value.length ? `cites ${value.length === 1 ? '1 record' : `${count(value.length)} records`}` : 'cites no record'
  if (key === 'inferred') return value === true ? 'marked as inferred' : null
  if (key === 'text' && typeof value === 'string') return `\u201c${tidy(value)}\u201d`
  if (key === 'body_markdown') return `document of ${plainValue(key, value)}`
  if (key === 'kind' && typeof value === 'string') return ((recommendationKindLabel as Record<string, string>)[value] ?? words(value)).toLowerCase()
  if (key === 'portfolio_id' && typeof value === 'string') return `portfolio ${portfolioName(value)}`
  // Sentences the model wrote, such as a rationale. The rows that follow show each one.
  if (Array.isArray(value) && value.length > 0 && value.every(isSentence)) {
    return `${words(key).toLowerCase()} of ${value.length === 1 ? '1 sentence' : `${count(value.length)} sentences`}`
  }
  return `${words(key.replace(/_id$/, '')).toLowerCase()} ${plainValue(key, value)}`
}

/** Tool arguments as a short phrase: "household HH-0007, invest amount $180,000". */
export function plainArgs(args: Record<string, unknown>): string {
  return Object.entries(args)
    .map(([k, v]) => plainArg(k, v))
    .filter((part): part is string => part != null)
    .join(', ')
}
