// The generated book for mock mode: 60 fictional households of the fictional
// Harbourline Bank. Six are fixed by hand, as docs/architecture/contracts.md
// section 3 requires. The rest come from a seeded generator. Nobody here is real.

import type {
  Account,
  AccountsData,
  CashFlowSummary,
  Evidence,
  ExternalFlow,
  Goal,
  Insight,
  InsightKind,
  Person,
  Profile,
  RiskBand,
  Score,
} from '../api/types'
import { date, daysBetween, money } from '../lib/format'

export const AS_OF = '2026-12-15'
export const SEED = 20261215
export const BANK = 'Harbourline Bank'

// A model portfolio, as the products gateway holds it. The API never sends
// this shape to the browser, so it is not in the generated types.
export interface Portfolio {
  portfolio_id: string
  name: string
  risk_band: RiskBand
  expected_return: number
  volatility: number
  fee_pct: number
  min_investment: number
  on_shelf: boolean
  disclosures: string[]
}

export const PORTFOLIOS: Portfolio[] = [
  {
    portfolio_id: 'MP-CON',
    name: 'Conservative Income',
    risk_band: 'conservative',
    expected_return: 0.038,
    volatility: 0.05,
    fee_pct: 0.005,
    min_investment: 10000,
    on_shelf: true,
    disclosures: ['The value of investments can fall as well as rise.'],
  },
  {
    portfolio_id: 'MP-BAL',
    name: 'Balanced Growth',
    risk_band: 'balanced',
    expected_return: 0.052,
    volatility: 0.09,
    fee_pct: 0.005,
    min_investment: 10000,
    on_shelf: true,
    disclosures: ['The value of investments can fall as well as rise.'],
  },
  {
    portfolio_id: 'MP-GRO',
    name: 'Long-Term Growth',
    risk_band: 'growth',
    expected_return: 0.066,
    volatility: 0.14,
    fee_pct: 0.005,
    min_investment: 10000,
    on_shelf: true,
    disclosures: ['The value of investments can fall as well as rise.', 'Suited to a horizon of ten years or more.'],
  },
  {
    portfolio_id: 'MP-THM',
    name: 'Thematic Opportunities',
    risk_band: 'growth',
    expected_return: 0.081,
    volatility: 0.22,
    fee_pct: 0.0095,
    min_investment: 25000,
    on_shelf: false,
    disclosures: ['Not on the approved shelf.'],
  },
]

export function portfolio(id: string): Portfolio | undefined {
  return PORTFOLIOS.find((p) => p.portfolio_id === id)
}

export interface Spec {
  n: number
  surname: string
  city: string
  segment: 'affluent' | 'mass_affluent'
  covered: boolean
  since: string
  members: Person[]
  risk: RiskBand
  kyc: string
  optOut?: boolean
  checking: number
  savings: number
  cd?: { amount: number; maturity: string; rate: number }
  retirement?: number
  brokerage?: number
  mortgage?: number
  income: number
  spending: number
  flow?: { counterparty: string; kind: ExternalFlow['kind']; monthly: number; months: number }
  oneOff?: { amount: number; date: string; description: string }
  commitments?: { label: string; amount: number; due: string }[]
  goals: { kind: Goal['kind']; label: string; target: number; date: string; baseline: number }[]
}

export interface Household {
  id: string
  spec: Spec
  profile: Profile
  accounts: AccountsData
  cashFlow: CashFlowSummary
  score: Score
  evidence: Record<string, Evidence>
  insights: Insight[]
  facts: { liquid: number; spending: number; commitmentsDue: number; floor: number; maxInvest: number }
  /** Stable refs, so plan text can cite records without building strings by hand. */
  refs: {
    liquid: string
    deposits: string
    investments: string
    liabilities: string
    income: string
    spending: string
    surplus: string
    heldAway: string
    flow: string | null
    cd: string | null
    oneOff: string | null
    kyc: string
    risk: string
    consent: string
    household: string
    score: string
    goals: string[]
    commitments: string[]
  }
}

const pad = (n: number, width = 4) => String(n).padStart(width, '0')
export const householdId = (n: number) => `HH-${pad(n)}`
const slug = (s: string) => s.toLowerCase().replace(/[^a-z0-9]+/g, '-').replace(/^-|-$/g, '')

export function isoAt(hours: number, minutes: number, seconds = 0, ms = 0): string {
  return new Date(2026, 11, 15, hours, minutes, seconds, ms).toISOString()
}

function addMonths(iso: string, months: number): string {
  const y = Number(iso.slice(0, 4))
  const m = Number(iso.slice(5, 7)) - 1 + months
  const d = new Date(Date.UTC(y, m, Number(iso.slice(8, 10))))
  return d.toISOString().slice(0, 10)
}

export function buildHousehold(spec: Spec): Household {
  const id = householdId(spec.n)
  const name = `The ${spec.surname} household`
  const evidence: Record<string, Evidence> = {}
  const ev = (ref: string, label: string, value: string, source: string, asOf: string | null = AS_OF) => {
    evidence[ref] = { ref, label, value, source, as_of: asOf }
    return ref
  }

  // Accounts
  const accounts: Account[] = []
  let k = 0
  const account = (
    kind: Account['kind'],
    accountName: string,
    balance: number,
    extra: Partial<Account> = {},
  ): Account => {
    k += 1
    const a: Account = {
      account_id: `ACC-${pad(spec.n * 10 + k, 5)}`,
      household_id: id,
      kind,
      name: accountName,
      balance,
      interest_rate: null,
      maturity_date: null,
      liquid: kind === 'checking' || kind === 'savings',
      opened_on: spec.since,
      ...extra,
    }
    accounts.push(a)
    const detail = a.maturity_date ? `${money(balance)}, matures ${date(a.maturity_date)}` : money(balance)
    ev(`banking:account:${a.account_id}`, accountName, detail, 'banking')
    return a
  }
  account('checking', 'Everyday Checking', spec.checking, { interest_rate: 0.001 })
  account('savings', 'Harbour Savings', spec.savings, { interest_rate: 0.021 })
  const cd = spec.cd
    ? account('cd', 'Certificate of Deposit', spec.cd.amount, {
        interest_rate: spec.cd.rate,
        maturity_date: spec.cd.maturity,
        opened_on: addMonths(spec.cd.maturity, -12),
      })
    : null
  if (spec.retirement) account('retirement', 'Retirement Account', spec.retirement)
  if (spec.brokerage) account('brokerage', 'Brokerage Account', spec.brokerage)
  if (spec.mortgage) account('mortgage', 'Home Mortgage', spec.mortgage, { interest_rate: 0.0415 })

  const liquid = spec.checking + spec.savings
  const deposits = liquid + (spec.cd?.amount ?? 0)
  const investments = (spec.retirement ?? 0) + (spec.brokerage ?? 0)
  const liabilities = spec.mortgage ?? 0
  const accountsData: AccountsData = {
    household_id: id,
    accounts,
    total_liquid_cash: liquid,
    total_deposits: deposits,
    total_investments_at_bank: investments,
    total_liabilities: liabilities,
  }

  // Cash flow
  const flows: ExternalFlow[] = spec.flow
    ? [
        {
          counterparty: spec.flow.counterparty,
          kind: spec.flow.kind,
          monthly_average: spec.flow.monthly,
          months_observed: spec.flow.months,
          total: spec.flow.monthly * spec.flow.months,
          first_seen: addMonths('2026-12-03', -(spec.flow.months - 1)),
          last_seen: '2026-12-03',
        },
      ]
    : []
  const heldAway = flows.reduce((sum, f) => sum + f.total, 0)
  const surplus = spec.income - spec.spending - (spec.flow?.monthly ?? 0)
  const oneOffTx = spec.oneOff ? `TX-${pad(spec.n * 1000 + 417, 7)}` : null
  const cashFlow: CashFlowSummary = {
    household_id: id,
    months: 24,
    monthly_income_avg: spec.income,
    monthly_spending_avg: spec.spending,
    monthly_surplus_avg: surplus,
    external_investment_flows: flows,
    large_one_offs:
      spec.oneOff && oneOffTx
        ? [
            {
              transaction_id: oneOffTx,
              date: spec.oneOff.date,
              amount: spec.oneOff.amount,
              category: 'one_off_inflow',
              description: spec.oneOff.description,
            },
          ]
        : [],
    estimated_held_away: heldAway,
  }

  // Profile
  const goals: Goal[] = spec.goals.map((g, i) => ({
    goal_id: `GOAL-${pad(spec.n)}-${i + 1}`,
    kind: g.kind,
    label: g.label,
    target_amount: g.target,
    target_date: g.date,
    priority: i + 1,
  }))
  const commitments = (spec.commitments ?? []).map((c, i) => ({
    commitment_id: `COM-${pad(spec.n)}-${i + 1}`,
    label: c.label,
    amount: c.amount,
    due_date: c.due,
  }))
  const profile: Profile = {
    household_id: id,
    name,
    city: spec.city,
    segment: spec.segment,
    advisor_id: spec.covered ? 'advisor-1' : null,
    covered: spec.covered,
    relationship_since: spec.since,
    members: spec.members,
    risk_tolerance: spec.risk,
    kyc_reviewed_on: spec.kyc,
    goals,
    commitments,
    life_events: spec.oneOff
      ? [{ event_id: `EVT-${pad(spec.n)}-1`, kind: 'windfall', label: spec.oneOff.description, date: spec.oneOff.date }]
      : [],
    consent: { marketing_opt_out: spec.optOut ?? false, wealth_data_use: true },
    declared_external_assets: null,
    vulnerable_flag: false,
    last_contact_on: spec.covered ? '2026-10-06' : null,
  }

  // Evidence records, with the refs the contract names.
  const refs: Household['refs'] = {
    liquid: ev(`banking:totals:${id}:liquid_cash`, 'Liquid cash', money(liquid), 'banking'),
    deposits: ev(`banking:totals:${id}:deposits`, 'Total deposits', money(deposits), 'banking'),
    investments: ev(`banking:totals:${id}:investments_at_bank`, 'Investments at this bank', money(investments), 'banking'),
    liabilities: ev(`banking:totals:${id}:liabilities`, 'Liabilities', money(liabilities), 'banking'),
    income: ev(`banking:cashflow:${id}:income`, 'Average monthly income, 24 months', money(spec.income), 'banking'),
    spending: ev(`banking:cashflow:${id}:spending`, 'Average monthly spending, 24 months', money(spec.spending), 'banking'),
    surplus: ev(`banking:cashflow:${id}:surplus`, 'Average monthly surplus, 24 months', money(surplus), 'banking'),
    heldAway: ev(
      `banking:cashflow:${id}:held_away`,
      'Estimated money held elsewhere',
      `${money(heldAway)}, the sum of observed transfers. An estimate, not a balance.`,
      'banking',
    ),
    flow: spec.flow
      ? ev(
          `banking:external_flow:${id}:${slug(spec.flow.counterparty)}`,
          `Transfers to ${spec.flow.counterparty}`,
          `${money(spec.flow.monthly)} a month for ${spec.flow.months} months, ${money(spec.flow.monthly * spec.flow.months)} in total`,
          'banking',
        )
      : null,
    cd: cd ? `banking:account:${cd.account_id}` : null,
    oneOff:
      spec.oneOff && oneOffTx
        ? ev(
            `banking:transaction:${oneOffTx}`,
            spec.oneOff.description,
            `${money(spec.oneOff.amount)} on ${date(spec.oneOff.date)}`,
            'banking',
            spec.oneOff.date,
          )
        : null,
    kyc: ev(`profile:kyc:${id}`, 'Customer record last reviewed', date(spec.kyc), 'profile', spec.kyc),
    risk: ev(`profile:risk:${id}`, 'Risk tolerance on file', spec.risk, 'profile', spec.kyc),
    consent: ev(
      `profile:consent:${id}`,
      'Marketing contact',
      spec.optOut ? 'Opted out' : 'Allowed',
      'profile',
      spec.kyc,
    ),
    household: ev(
      `profile:household:${id}`,
      'Advisor coverage',
      spec.covered ? 'Covered by Maya Okafor' : 'No advisor assigned',
      'profile',
    ),
    score: '',
    goals: goals.map((g) =>
      ev(`profile:goal:${g.goal_id}`, `Goal: ${g.label}`, `${money(g.target_amount)} by ${date(g.target_date)}`, 'profile', spec.kyc),
    ),
    commitments: commitments.map((c) =>
      ev(`profile:commitment:${c.commitment_id}`, `Commitment: ${c.label}`, `${money(c.amount)} due ${date(c.due_date)}`, 'profile', spec.kyc),
    ),
  }

  // Policy facts, the same sums rule R3 does.
  const commitmentsDue = commitments
    .filter((c) => daysBetween(AS_OF, c.due_date) >= 0 && daysBetween(AS_OF, c.due_date) <= 365)
    .reduce((sum, c) => sum + c.amount, 0)
  const floor = 6 * spec.spending + commitmentsDue
  const maxInvest = Math.max(0, Math.floor((liquid - floor) / 100) * 100)
  const excess = Math.max(0, liquid - floor)

  // Scorecard. It stands in for a deployed predictive model.
  const cdDays = spec.cd ? daysBetween(AS_OF, spec.cd.maturity) : null
  const maturingSoon = cdDays != null && cdDays >= 0 && cdDays <= 60
  const stale = daysBetween(spec.kyc, AS_OF) > 365
  const reasons = [
    { code: 'IDLE_CASH', label: 'Cash above the floor', contribution: Math.min(40, excess / 3000) },
    { code: 'MONEY_LEAVING', label: 'Regular transfers to an outside firm', contribution: Math.min(25, (spec.flow?.monthly ?? 0) / 100) },
    { code: 'MATURING_DEPOSIT', label: 'Deposit maturing within 60 days', contribution: maturingSoon ? 15 : 0 },
    { code: 'ONE_OFF_INFLOW', label: 'Large one-off inflow', contribution: spec.oneOff ? 12 : 0 },
    { code: 'NO_ADVISOR', label: 'No advisor assigned', contribution: spec.covered ? 0 : 10 },
  ]
    .filter((r) => r.contribution > 0)
    .map((r) => ({ ...r, contribution: Math.round(r.contribution * 10) / 10 }))
    .sort((a, b) => b.contribution - a.contribution)
  const total = Math.min(100, Math.round(reasons.reduce((s, r) => s + r.contribution, 0) * 10) / 10)
  const score: Score = {
    household_id: id,
    score: total,
    band: total >= 60 ? 'high' : total >= 35 ? 'medium' : 'low',
    reason_codes: reasons,
    model_version: 'scorecard-1.0',
  }
  refs.score = ev(`scoring:score:${id}`, 'Priority score', `${total} of 100 (scorecard-1.0)`, 'scoring')

  // Insights
  const insights: Insight[] = []
  const insight = (kind: InsightKind, headline: string, detail: string, amount: number | null, evRefs: (string | null)[]) => {
    insights.push({
      insight_id: `INS-${pad(spec.n)}-${insights.length + 1}`,
      household_id: id,
      household_name: name,
      kind,
      headline,
      detail,
      amount,
      evidence: evRefs.filter((r): r is string => r != null).map((r) => evidence[r]!),
      score: total,
      plan_id: null,
      created_at: isoAt(2, 0, spec.n % 60),
    })
  }
  if (!spec.covered) {
    if (stale) {
      insight(
        'stale_record',
        `Customer record last reviewed on ${date(spec.kyc)}`,
        `That is more than 12 months ago. Until the record is confirmed, only a request for details can go out.`,
        null,
        [refs.kyc],
      )
    }
    if (spec.flow) {
      insight(
        'money_in_motion',
        `${money(spec.flow.monthly)} a month leaves for ${spec.flow.counterparty}`,
        `Seen in each of the last ${spec.flow.months} months, ${money(heldAway)} in total. The balance held there is an estimate.`,
        spec.flow.monthly,
        [refs.flow, refs.heldAway],
      )
    }
    if (spec.cd && maturingSoon) {
      insight(
        'maturing_deposit',
        `${money(spec.cd.amount)} certificate of deposit matures on ${date(spec.cd.maturity)}`,
        `That is ${cdDays} days away. With no instruction it rolls over at the standard rate.`,
        spec.cd.amount,
        [refs.cd],
      )
    }
    if (spec.oneOff) {
      insight(
        'life_event',
        `${spec.oneOff.description}: ${money(spec.oneOff.amount)} arrived on ${date(spec.oneOff.date)}`,
        `The money is still in cash.`,
        spec.oneOff.amount,
        [refs.oneOff, refs.liquid],
      )
    }
    if (excess >= 20000) {
      insight(
        'idle_cash',
        `${money(excess)} in cash above the cash floor`,
        `Liquid cash is ${money(liquid)}. Six months of spending${commitmentsDue ? ' plus commitments due within a year' : ''} comes to ${money(floor)}.`,
        excess,
        [refs.liquid, refs.spending, ...refs.commitments],
      )
    }
    commitments.forEach((c, i) => {
      insight(
        'upcoming_commitment',
        `${c.label} of ${money(c.amount)} is due on ${date(c.due_date)}`,
        `The cash floor keeps this amount aside.`,
        c.amount,
        [refs.commitments[i] ?? null],
      )
    })
  }

  return {
    id,
    spec,
    profile,
    accounts: accountsData,
    cashFlow,
    score,
    evidence,
    insights,
    facts: { liquid, spending: spec.spending, commitmentsDue, floor, maxInvest },
    refs,
  }
}

// ---- the households fixed by hand ----------------------------------------------

const retire = (label: string, target: number, dateIso: string, baseline: number) =>
  ({ kind: 'retirement', label, target, date: dateIso, baseline }) as const

export const FIXED: Spec[] = [
  {
    n: 7,
    surname: 'Adeyemi-Clarke',
    city: 'Portland',
    segment: 'affluent',
    covered: false,
    since: '2011-04-18',
    members: [
      { name: 'Tunde Adeyemi-Clarke', age: 52, role: 'primary', occupation: 'Product director' },
      { name: 'Rowan Adeyemi-Clarke', age: 50, role: 'partner', occupation: 'School administrator' },
      { name: 'Imani Adeyemi-Clarke', age: 17, role: 'dependent', occupation: null },
    ],
    risk: 'balanced',
    kyc: '2026-07-08',
    checking: 38000,
    savings: 176000,
    cd: { amount: 85000, maturity: '2027-01-20', rate: 0.041 },
    retirement: 142000,
    mortgage: 268000,
    income: 14900,
    spending: 9800,
    flow: { counterparty: 'Larkspur Securities', kind: 'brokerage', monthly: 2500, months: 24 },
    commitments: [{ label: 'University tuition', amount: 48000, due: '2027-08-15' }],
    goals: [
      retire('Retire at 65', 1900000, '2039-06-30', 0.58),
      { kind: 'education', label: 'University for Imani', target: 192000, date: '2027-08-15', baseline: 0.83 },
    ],
  },
  {
    n: 19,
    surname: 'Marchetti',
    city: 'Providence',
    segment: 'affluent',
    covered: false,
    since: '2008-09-02',
    members: [
      { name: 'Paolo Marchetti', age: 61, role: 'primary', occupation: 'Civil engineer' },
      { name: 'Lucia Marchetti', age: 59, role: 'partner', occupation: 'Pharmacist' },
    ],
    risk: 'balanced',
    kyc: '2025-06-02',
    checking: 22000,
    savings: 138000,
    retirement: 310000,
    income: 12400,
    spending: 6400,
    goals: [retire('Retire at 66', 1400000, '2031-09-30', 0.64)],
  },
  {
    n: 23,
    surname: 'Lindqvist-Osei',
    city: 'Tacoma',
    segment: 'affluent',
    covered: false,
    since: '2015-02-11',
    members: [
      { name: 'Astrid Lindqvist-Osei', age: 44, role: 'primary', occupation: 'Anaesthetist' },
      { name: 'Kwabena Lindqvist-Osei', age: 46, role: 'partner', occupation: 'Architect' },
    ],
    risk: 'growth',
    kyc: '2026-03-19',
    optOut: true,
    checking: 31000,
    savings: 152000,
    brokerage: 64000,
    mortgage: 412000,
    income: 21500,
    spending: 7100,
    flow: { counterparty: 'Tidewater Retirement', kind: 'retirement_provider', monthly: 1800, months: 24 },
    goals: [retire('Retire at 62', 2600000, '2044-05-31', 0.49)],
  },
  {
    n: 31,
    surname: 'Baptiste',
    city: 'Savannah',
    segment: 'mass_affluent',
    covered: false,
    since: '2003-06-24',
    members: [{ name: 'Celestine Baptiste', age: 67, role: 'primary', occupation: 'Retired teacher' }],
    risk: 'conservative',
    kyc: '2026-05-27',
    checking: 18000,
    savings: 112000,
    retirement: 186000,
    income: 6900,
    spending: 5200,
    flow: { counterparty: 'Quillmere Invest', kind: 'robo_adviser', monthly: 600, months: 14 },
    goals: [{ kind: 'legacy', label: 'Leave $250,000 to family', target: 250000, date: '2046-12-31', baseline: 0.61 }],
  },
  {
    n: 42,
    surname: 'Varga-Whitfield',
    city: 'Annapolis',
    segment: 'affluent',
    covered: false,
    since: '2013-11-05',
    members: [
      { name: 'Dorottya Varga-Whitfield', age: 48, role: 'primary', occupation: 'Orthodontist' },
      { name: 'Miles Varga-Whitfield', age: 51, role: 'partner', occupation: 'Yacht surveyor' },
    ],
    risk: 'growth',
    kyc: '2026-09-30',
    checking: 64000,
    savings: 626000,
    retirement: 228000,
    income: 19200,
    spending: 11500,
    oneOff: { amount: 540000, date: '2026-09-14', description: 'Property sale proceeds' },
    goals: [
      retire('Retire at 63', 3200000, '2041-03-31', 0.46),
      { kind: 'home', label: 'Buy a smaller home', target: 450000, date: '2029-06-30', baseline: 0.88 },
    ],
  },
  {
    n: 55,
    surname: 'Castellanos',
    city: 'Charleston',
    segment: 'affluent',
    covered: true,
    since: '2009-01-20',
    members: [
      { name: 'Ines Castellanos', age: 57, role: 'primary', occupation: 'Hospital administrator' },
      { name: 'Rafael Castellanos', age: 58, role: 'partner', occupation: 'Restaurant owner' },
    ],
    risk: 'balanced',
    kyc: '2026-10-06',
    checking: 27000,
    savings: 68000,
    retirement: 540000,
    brokerage: 310000,
    mortgage: 96000,
    income: 17800,
    spending: 9400,
    goals: [retire('Retire at 64', 2400000, '2033-08-31', 0.79)],
  },
  // Seven more that the overnight job planned. All pass on the fast lane.
  {
    n: 3,
    surname: 'Okonkwo-Hale',
    city: 'Duluth',
    segment: 'affluent',
    covered: false,
    since: '2012-07-09',
    members: [
      { name: 'Chidi Okonkwo-Hale', age: 55, role: 'primary', occupation: 'Logistics manager' },
      { name: 'Bettina Okonkwo-Hale', age: 53, role: 'partner', occupation: 'Physiotherapist' },
    ],
    risk: 'balanced',
    kyc: '2026-04-14',
    checking: 21000,
    savings: 75000,
    cd: { amount: 120000, maturity: '2027-01-08', rate: 0.0395 },
    retirement: 205000,
    income: 11800,
    spending: 6900,
    goals: [retire('Retire at 65', 1500000, '2036-10-31', 0.6)],
  },
  {
    n: 11,
    surname: 'Thornbury',
    city: 'Mystic',
    segment: 'affluent',
    covered: false,
    since: '2016-03-01',
    members: [
      { name: 'Gideon Thornbury', age: 41, role: 'primary', occupation: 'Software engineer' },
      { name: 'Priya Thornbury', age: 39, role: 'partner', occupation: 'Veterinarian' },
    ],
    risk: 'growth',
    kyc: '2026-08-21',
    checking: 26000,
    savings: 122000,
    brokerage: 48000,
    mortgage: 365000,
    income: 18600,
    spending: 8200,
    flow: { counterparty: 'Tidewater Retirement', kind: 'retirement_provider', monthly: 3100, months: 24 },
    goals: [retire('Retire at 60', 2800000, '2045-07-31', 0.44)],
  },
  {
    n: 14,
    surname: 'Nakashima-Boyd',
    city: 'Portland',
    segment: 'affluent',
    covered: false,
    since: '2010-10-12',
    members: [
      { name: 'Haruka Nakashima-Boyd', age: 49, role: 'primary', occupation: 'Patent attorney' },
      { name: 'Callum Nakashima-Boyd', age: 50, role: 'partner', occupation: 'Furniture maker' },
    ],
    risk: 'balanced',
    kyc: '2026-06-03',
    checking: 42000,
    savings: 198000,
    retirement: 264000,
    mortgage: 188000,
    income: 16900,
    spending: 10400,
    commitments: [{ label: 'Home renovation', amount: 60000, due: '2027-05-01' }],
    goals: [retire('Retire at 64', 2100000, '2041-02-28', 0.55)],
  },
  {
    n: 26,
    surname: 'Delacroix',
    city: 'Savannah',
    segment: 'mass_affluent',
    covered: false,
    since: '2006-05-15',
    members: [{ name: 'Marguerite Delacroix', age: 63, role: 'primary', occupation: 'Bookkeeper' }],
    risk: 'conservative',
    kyc: '2026-02-09',
    checking: 14000,
    savings: 74000,
    cd: { amount: 60000, maturity: '2027-02-02', rate: 0.04 },
    retirement: 172000,
    income: 7400,
    spending: 5900,
    flow: { counterparty: 'Quillmere Invest', kind: 'robo_adviser', monthly: 1400, months: 19 },
    goals: [retire('Retire at 66', 780000, '2029-11-30', 0.66)],
  },
  {
    n: 38,
    surname: 'Halvorsen-Mbeki',
    city: 'Tacoma',
    segment: 'affluent',
    covered: false,
    since: '2017-08-28',
    members: [
      { name: 'Sindre Halvorsen-Mbeki', age: 38, role: 'primary', occupation: 'Marine pilot' },
      { name: 'Thandi Halvorsen-Mbeki', age: 36, role: 'partner', occupation: 'Data analyst' },
    ],
    risk: 'growth',
    kyc: '2026-11-02',
    checking: 33000,
    savings: 172000,
    mortgage: 298000,
    income: 17200,
    spending: 9100,
    flow: { counterparty: 'Larkspur Securities', kind: 'brokerage', monthly: 2000, months: 22 },
    goals: [retire('Retire at 60', 2500000, '2048-04-30', 0.42)],
  },
  {
    n: 47,
    surname: 'Quigley-Tran',
    city: 'Charleston',
    segment: 'mass_affluent',
    covered: false,
    since: '2014-12-01',
    members: [
      { name: 'Fintan Quigley-Tran', age: 46, role: 'primary', occupation: 'High school principal' },
      { name: 'Linh Quigley-Tran', age: 45, role: 'partner', occupation: 'Dental hygienist' },
    ],
    risk: 'balanced',
    kyc: '2026-01-26',
    checking: 19000,
    savings: 113000,
    retirement: 121000,
    mortgage: 214000,
    income: 12100,
    spending: 7400,
    oneOff: { amount: 90000, date: '2026-10-22', description: 'Inheritance received' },
    goals: [retire('Retire at 65', 1600000, '2045-09-30', 0.51)],
  },
  {
    n: 52,
    surname: 'Petrakis',
    city: 'Providence',
    segment: 'affluent',
    covered: false,
    since: '2005-03-07',
    members: [
      { name: 'Eleni Petrakis', age: 58, role: 'primary', occupation: 'Importer' },
      { name: 'Stavros Petrakis', age: 60, role: 'partner', occupation: 'Retired ferry captain' },
    ],
    risk: 'balanced',
    kyc: '2026-09-11',
    checking: 16000,
    savings: 58000,
    cd: { amount: 150000, maturity: '2026-12-29', rate: 0.0425 },
    retirement: 390000,
    income: 10900,
    spending: 6200,
    goals: [retire('Retire at 66', 1700000, '2034-06-30', 0.69)],
  },
]

// ---- the generated rest ------------------------------------------------------------

function mulberry32(seed: number) {
  let a = seed >>> 0
  return () => {
    a = (a + 0x6d2b79f5) >>> 0
    let t = a
    t = Math.imul(t ^ (t >>> 15), t | 1)
    t ^= t + Math.imul(t ^ (t >>> 7), t | 61)
    return ((t ^ (t >>> 14)) >>> 0) / 4294967296
  }
}

const SURNAMES = [
  'Abernathy', 'Ashdown', 'Brannigan', 'Chaudhry-Lowe', 'Dimitrov', 'Eze', 'Fairweather', 'Galloway-Sato',
  'Haddad', 'Iverson', 'Jablonski', 'Kowalczyk-Reid', 'Lachance', 'Montague', 'Ng-Fairbairn', 'Oyelaran',
  'Pemberton', 'Qureshi', 'Ravensworth', 'Sokolova', 'Tanaka-Brooks', 'Underhill', 'Vasquez-Lind', 'Wetherby',
  'Xu-Hartley', 'Yeboah', 'Zielinski', 'Arkwright', 'Bellamy-Nwosu', 'Corrigan', 'Dunmore', 'Espinoza-Kline',
  'Farrow', 'Greaves', 'Holloway-Ito', 'Ibekwe', 'Juarez-Penn', 'Kettering', 'Lombardi', 'Mwangi',
  'Northcott', 'Olawale', 'Prescott-Dang', 'Rahimi', 'Sandoval-Kerr', 'Trevelyan', 'Ueda', 'Winterbourne',
]
const FIRST = [
  'Alma', 'Bram', 'Cora', 'Dario', 'Edda', 'Felix', 'Greta', 'Hollis', 'Ines', 'Jonas', 'Keiko', 'Lorne',
  'Mira', 'Nico', 'Odile', 'Pavel', 'Quinn', 'Rhea', 'Soren', 'Talia', 'Umar', 'Vera', 'Wendell', 'Yara',
]
const JOBS = ['Surveyor', 'Nurse practitioner', 'Accountant', 'Electrician', 'Librarian', 'Sales director', 'Optician', 'Pilot', 'Chef', 'Translator']
const CITIES = ['Portland', 'Providence', 'Savannah', 'Tacoma', 'Charleston', 'Duluth', 'Annapolis', 'Mystic']
const FIRMS: { name: string; kind: ExternalFlow['kind'] }[] = [
  { name: 'Larkspur Securities', kind: 'brokerage' },
  { name: 'Tidewater Retirement', kind: 'retirement_provider' },
  { name: 'Quillmere Invest', kind: 'robo_adviser' },
]

function generated(): Spec[] {
  const rand = mulberry32(SEED)
  const pick = <T,>(list: T[]): T => list[Math.floor(rand() * list.length)]!
  const between = (lo: number, hi: number, step: number) => lo + Math.round((rand() * (hi - lo)) / step) * step
  const taken = new Set(FIXED.map((s) => s.n))
  const specs: Spec[] = []
  let surname = 0
  let eligibleSeen = 0
  for (let n = 1; n <= 60; n += 1) {
    if (taken.has(n)) continue
    // 19 more covered households make 20 covered and 40 uncovered in all.
    const eligible = n % 5 !== 1 && n % 5 !== 3
    const covered = eligible && eligibleSeen++ % 3 !== 0
    const age = between(34, 68, 1)
    const name = SURNAMES[surname++ % SURNAMES.length]!
    const spending = between(4200, 8800, 100)
    const kindRoll = rand()
    // Small signals only, so none of these outranks a planned household.
    const feature = covered ? 'none' : kindRoll < 0.28 ? 'flow' : kindRoll < 0.5 ? 'cd' : kindRoll < 0.74 ? 'idle' : 'none'
    const cushion = feature === 'idle' ? between(24000, 58000, 1000) : between(2000, 14000, 1000)
    const liquid = 6 * spending + cushion
    const checking = between(6000, 18000, 500)
    const firm = pick(FIRMS)
    const members: Person[] = [{ name: `${pick(FIRST)} ${name}`, age, role: 'primary', occupation: pick(JOBS) }]
    if (rand() < 0.6) members.push({ name: `${pick(FIRST)} ${name}`, age: age + between(-4, 4, 1), role: 'partner', occupation: pick(JOBS) })
    specs.push({
      n,
      surname: name,
      city: pick(CITIES),
      segment: rand() < 0.45 ? 'affluent' : 'mass_affluent',
      covered,
      since: `${between(2002, 2021, 1)}-${String(between(1, 12, 1)).padStart(2, '0')}-${String(between(1, 28, 1)).padStart(2, '0')}`,
      members,
      risk: pick<RiskBand>(['conservative', 'balanced', 'balanced', 'growth']),
      kyc: `2026-${String(between(1, 11, 1)).padStart(2, '0')}-${String(between(1, 28, 1)).padStart(2, '0')}`,
      checking,
      savings: liquid - checking,
      cd: feature === 'cd' ? { amount: between(25000, 70000, 5000), maturity: `2027-01-${String(between(4, 30, 1)).padStart(2, '0')}`, rate: 0.039 } : undefined,
      retirement: between(60000, 320000, 1000),
      mortgage: rand() < 0.55 ? between(90000, 340000, 1000) : undefined,
      income: spending + between(900, 4200, 100),
      spending,
      flow: feature === 'flow' ? { counterparty: firm.name, kind: firm.kind, monthly: between(300, 900, 50), months: between(8, 24, 1) } : undefined,
      goals: [retire(`Retire at ${Math.max(age + 2, 65)}`, between(700000, 1800000, 50000), `${2026 + Math.max(2, 65 - age)}-06-30`, 0.5 + rand() * 0.3)],
    })
  }
  return specs
}

export const HOUSEHOLDS: Household[] = [...FIXED, ...generated()].map(buildHousehold).sort((a, b) => a.spec.n - b.spec.n)

export function household(id: string): Household | undefined {
  return HOUSEHOLDS.find((h) => h.id === id)
}
