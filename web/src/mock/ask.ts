// Mock-mode answers for the Ask panel. Like the backend's scripted model, this
// has prepared answers only. Each one is built from the same records the
// screens show, and every fact carries a numbered citation.

import type { Evidence, Plan } from '../api/types'
import { date, money, plural, tidy } from '../lib/format'
import { laneLabel, ruleName } from '../lib/labels'
import { HOUSEHOLDS, type Household } from './book'

export interface Built {
  markdown: string
  citations: Evidence[]
  /** The tools the agent called, by catalogue name, as the backend reads them from the audit log. */
  toolsUsed: string[]
  /** Tools the agent looked up through discovery and was then given. */
  toolsFound: string[]
}

class Cites {
  readonly list: Evidence[] = []
  constructor(private readonly lookup: (ref: string) => Evidence | undefined) {}
  /** Returns the mark for a record, for example "[2]". */
  mark(ref: string | null | undefined): string {
    if (!ref) return ''
    const found = this.lookup(ref)
    if (!found) return ''
    let i = this.list.findIndex((e) => e.ref === ref)
    if (i < 0) {
      this.list.push(found)
      i = this.list.length - 1
    }
    return ` [${i + 1}]`
  }
}

interface Topic {
  question: string
  match: RegExp
  answer: (c: Cites, h: Household, plan: Plan | undefined) => string
  /** What the agent calls for this question. The default is the household's records. */
  tools?: string[]
  /** A tool the agent has to look up first, because it is not in its starting set. */
  found?: string[]
}

const HOUSEHOLD_TOOLS = ['banking.get_accounts', 'banking.get_cash_flow_summary']
const BOOK_TOOLS = ['book.list_queue', 'book.list_insights']

const HOUSEHOLD_TOPICS: Topic[] = [
  {
    // The Ask agent starts without the planning engine. It looks the tool up, then uses it.
    question: 'What is the chance of meeting this household\u2019s goals?',
    match: /chance|probab|likel|on track|meet(ing)? .*goal|\bgoals?\b/i,
    tools: ['book.get_plan', 'catalogue.find_tools', 'planning.project_plan'],
    found: ['planning.project_plan'],
    answer: (c, _h, plan) => {
      const projection = plan?.projection
      if (!projection) return 'This household has no plan with a projection, so there is nothing to estimate from.'
      const percent = (p: number) => `${Math.round(p * 100)}%`
      const lines = projection.goal_results.map((g) => `- ${g.label}: ${percent(g.probability_proposed)} with the plan, ${percent(g.probability_baseline)} if nothing changes${c.mark(`planning:goal:${projection.projection_id}:${g.goal_id}`)}`)
      return [`The planning engine was run for the plan\u2019s investment of ${money(projection.inputs.invest_amount)}${c.mark(`planning:projection:${projection.projection_id}`)}:`, ...lines, 'These are the engine\u2019s estimates, not a promise.'].join('\n')
    },
  },
  {
    question: 'Why this amount and not more?',
    match: /why.*(amount|more|much)|how much|most.*invest|limit/i,
    answer: (c, h, plan) => {
      const f = h.facts
      const rec = plan?.recommendations.find((r) => r.kind === 'invest_cash')
      const lines = [
        `The cash-floor rule sets the limit. Liquid cash is ${money(f.liquid)}${c.mark(h.refs.liquid)}. Six months of spending at ${money(f.spending)} a month is ${money(6 * f.spending)}${c.mark(h.refs.spending)}.`,
      ]
      if (f.commitmentsDue) lines.push(`Commitments due within 12 months add ${money(f.commitmentsDue)}${c.mark(h.refs.commitments[0])}.`)
      lines.push(`That makes a floor of ${money(f.floor)}, so the most that can be invested is ${money(f.maxInvest)}.`)
      if (rec) {
        const refused = rec.denied_attempts
          .map((d) => `${ruleName(d.rule_id)}`)
          .join(' and the ')
        lines.push(
          rec.denied_attempts.length
            ? `The agent was refused by the ${refused} before it proposed ${money(rec.amount)}, which passed.`
            : `The agent proposed ${money(rec.amount)}, which passed first time.`,
        )
      }
      return lines.join(' ')
    },
  },
  {
    question: 'Where does the held-away estimate come from?',
    match: /held|elsewhere|outside|estimate|larkspur|tidewater|quillmere|inferred/i,
    answer: (c, h) => {
      const flow = h.spec.flow
      if (!flow) return `No regular transfers to outside investment firms were seen in the last 24 months${c.mark(h.refs.heldAway)}. Nothing is estimated as held elsewhere.`
      return [
        `It comes from transfers, not from a balance. ${money(flow.monthly)} a month went to ${flow.counterparty} in each of ${flow.months} months${c.mark(h.refs.flow)}.`,
        `The sum is ${money(flow.monthly * flow.months)}${c.mark(h.refs.heldAway)}. The bank cannot see what it is worth today, so the plan marks it as inferred. Confirm it with the customer.`,
      ].join(' ')
    },
  },
  {
    question: 'What should I confirm with the customer first?',
    match: /confirm|ask the customer|open question|first|meeting/i,
    answer: (c, h, plan) => {
      const items = plan?.open_questions.map((q) => `- ${q.text}${c.mark(q.refs[0])}`) ?? []
      const inferred = plan?.balance_sheet?.lines.filter((l) => l.inferred) ?? []
      const lead = items.length ? `The agent left ${plural(items.length, 'open question')}:` : 'The agent left no open questions.'
      const tail = inferred.length
        ? `\n\nAlso confirm the inferred line: ${inferred.map((l) => `${l.label}, ${money(l.amount)}${c.mark(l.refs[0])}`).join('; ')}.`
        : ''
      return `${lead}\n\n${items.join('\n')}${tail}\n\nRisk tolerance on file is ${h.spec.risk}${c.mark(h.refs.risk)}.`
    },
  },
  {
    question: 'Which rules did this plan have to pass?',
    match: /rule|check|polic|refus|denied|re-?plan/i,
    answer: (c, h, plan) => {
      if (!plan) return `No plan has been prepared for ${h.profile.name} yet. The customer record was reviewed on ${date(h.spec.kyc)}${c.mark(h.refs.kyc)}.`
      const lines: string[] = [`This plan is in the lane "${laneLabel[plan.lane]}". ${plan.lane_reasons[0] ?? ''}`, '']
      plan.recommendations.forEach((r) => {
        r.denied_attempts.forEach((d) => lines.push(`- Refused by the ${ruleName(d.rule_id)}: ${tidy(d.message)}`))
        r.rule_results.forEach((x) => lines.push(`- ${r.title}: passed the ${ruleName(x.rule_id)}. ${tidy(x.message)}`))
      })
      lines.push('', `The record these rules read was reviewed on ${date(h.spec.kyc)}${c.mark(h.refs.kyc)}. Risk tolerance on file is ${h.spec.risk}${c.mark(h.refs.risk)}.`)
      return lines.join('\n')
    },
  },
  {
    question: 'What does the customer record say?',
    match: /record|risk|profile|goal|consent|who/i,
    answer: (c, h) => {
      const goals = h.profile.goals.map((g, i) => `- ${g.label}: ${money(g.target_amount)} by ${date(g.target_date)}${c.mark(h.refs.goals[i])}`)
      return [
        `The record was last reviewed on ${date(h.spec.kyc)}${c.mark(h.refs.kyc)}. Risk tolerance is ${h.spec.risk}${c.mark(h.refs.risk)}.`,
        `Marketing contact is ${h.spec.optOut ? 'not allowed. The customer opted out' : 'allowed'}${c.mark(h.refs.consent)}. ${h.spec.covered ? 'An advisor covers this household' : 'No advisor is assigned'}${c.mark(h.refs.household)}.`,
        '',
        'Goals on file:',
        '',
        ...goals,
      ].join('\n')
    },
  },
]

const uncovered = () => HOUSEHOLDS.filter((h) => !h.spec.covered)
const evidenceOf = (ref: string) => HOUSEHOLDS.find((h) => h.evidence[ref])?.evidence[ref]

interface BookTopic {
  question: string
  match: RegExp
  answer: (c: Cites, plans: Plan[]) => string
}

const BOOK_TOPICS: BookTopic[] = [
  {
    question: 'Which deposits mature in the next 60 days?',
    match: /matur|deposit|certificate|\bcd\b/i,
    answer: (c) => {
      const rows = uncovered()
        .filter((h) => h.insights.some((i) => i.kind === 'maturing_deposit'))
        .sort((a, b) => a.spec.cd!.maturity.localeCompare(b.spec.cd!.maturity))
      const total = rows.reduce((sum, h) => sum + h.spec.cd!.amount, 0)
      return [
        `${plural(rows.length, 'household')} with no advisor ${rows.length === 1 ? 'has a deposit' : 'have deposits'} maturing within 60 days, ${money(total)} in all:`,
        '',
        ...rows.map((h) => `- ${h.profile.name}: ${money(h.spec.cd!.amount)} on ${date(h.spec.cd!.maturity)}${c.mark(h.refs.cd)}`),
      ].join('\n')
    },
  },
  {
    question: 'Where is money leaving for outside firms?',
    match: /leav|outside|firm|motion|away|transfer/i,
    answer: (c) => {
      const rows = uncovered()
        .filter((h) => h.spec.flow)
        .sort((a, b) => b.spec.flow!.monthly - a.spec.flow!.monthly)
      const monthly = rows.reduce((sum, h) => sum + h.spec.flow!.monthly, 0)
      return [
        `${plural(rows.length, 'household')} with no advisor ${rows.length === 1 ? 'sends' : 'send'} money to an outside investment firm every month, ${money(monthly)} a month in all. The largest:`,
        '',
        ...rows.slice(0, 6).map((h) => `- ${h.profile.name}: ${money(h.spec.flow!.monthly)} a month to ${h.spec.flow!.counterparty}${c.mark(h.refs.flow)}`),
      ].join('\n')
    },
  },
  {
    question: 'Which plans did the agent have to re-plan?',
    match: /re-?plan|refus|denied|rule/i,
    answer: (c, plans) => {
      const rows = plans.filter((p) => p.recommendations.some((r) => r.denied_attempts.length))
      return [
        `The policy refused a proposal in ${plural(rows.length, 'plan')} overnight. In each case the agent had to change the plan. It cannot skip the rule.`,
        '',
        ...rows.map((p) => {
          const denials = p.recommendations.flatMap((r) => r.denied_attempts)
          const h = HOUSEHOLDS.find((x) => x.id === p.household_id)!
          return `- ${p.household_name}: ${denials.map((d) => ruleName(d.rule_id)).join(', then the ')}. Liquid cash is ${money(h.facts.liquid)}${c.mark(h.refs.liquid)}.`
        }),
      ].join('\n')
    },
  },
  {
    question: 'Who has the most idle cash?',
    match: /idle|most cash|cash/i,
    answer: (c) => {
      const rows = uncovered()
        .map((h) => ({ h, excess: h.facts.liquid - h.facts.floor }))
        .filter((x) => x.excess > 0)
        .sort((a, b) => b.excess - a.excess)
        .slice(0, 5)
      return [
        'Idle cash here means liquid cash above six months of spending and commitments due within a year. The five largest among households with no advisor:',
        '',
        ...rows.map(({ h, excess }) => `- ${h.profile.name}: ${money(excess)} above the floor${c.mark(h.refs.liquid)}`),
      ].join('\n')
    },
  },
  {
    question: 'Which households can I not contact yet?',
    match: /contact|opt|hold|stale|data/i,
    answer: (c, plans) => {
      const rows = plans.filter((p) => p.lane === 'hold' || p.lane === 'data_request')
      return [
        `${plural(rows.length, 'plan')} cannot go out:`,
        '',
        ...rows.map((p) => {
          const h = HOUSEHOLDS.find((x) => x.id === p.household_id)!
          return `- ${p.household_name}: ${p.lane_reasons[0]}${c.mark(p.lane === 'hold' ? h.refs.consent : h.refs.kyc)}`
        }),
      ].join('\n')
    },
  },
]

const FALLBACK =
  'The scripted model has prepared answers only. Try one of the suggested questions. With a model key set, the Ask agent answers free questions from the same records, read-only.'

export function suggestions(h: Household | undefined): string[] {
  return (h ? HOUSEHOLD_TOPICS : BOOK_TOPICS).slice(0, 5).map((t) => t.question)
}

export function answer(
  question: string,
  h: Household | undefined,
  plan: Plan | undefined,
  plans: Plan[],
  planEvidence: Record<string, Evidence> = {},
): Built & { followUps: string[] } {
  if (h) {
    const c = new Cites((ref) => h.evidence[ref] ?? planEvidence[ref])
    const topic = HOUSEHOLD_TOPICS.find((t) => t.question === question) ?? HOUSEHOLD_TOPICS.find((t) => t.match.test(question))
    return {
      markdown: topic ? topic.answer(c, h, plan) : FALLBACK,
      citations: c.list,
      toolsUsed: topic ? (topic.tools ?? HOUSEHOLD_TOOLS) : [],
      toolsFound: topic?.found ?? [],
      followUps: HOUSEHOLD_TOPICS.filter((t) => t !== topic).slice(0, 3).map((t) => t.question),
    }
  }
  const c = new Cites(evidenceOf)
  const topic = BOOK_TOPICS.find((t) => t.question === question) ?? BOOK_TOPICS.find((t) => t.match.test(question))
  return {
    markdown: topic ? topic.answer(c, plans) : FALLBACK,
    citations: c.list,
    toolsUsed: topic ? BOOK_TOOLS : [],
    toolsFound: [],
    followUps: BOOK_TOPICS.filter((t) => t !== topic).slice(0, 3).map((t) => t.question),
  }
}
