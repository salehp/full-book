import { describe, expect, it } from 'vitest'
import type { RuleResult } from '../api/types'
import { actorLabel, appliesToLabel, eventKindLabel, factLabel, factValue, namePortfolios, plainArgs, plainValue, refusalSentence, ruleName, toolLabel, toolList, withoutSignIn, words } from './labels'

describe('plain words for rule facts and tool arguments', () => {
  it('writes amounts as money and counts as counts', () => {
    expect(plainValue('liquid_cash', 214000)).toBe('$214,000')
    expect(plainValue('commitments_due_12_months', 48000)).toBe('$48,000')
    expect(plainValue('months_of_spending', 6)).toBe('6')
    expect(plainValue('limit_days', 365)).toBe('365')
    expect(plainValue('commitment_window_days', 365)).toBe('365')
    expect(plainValue('review_above', 250000)).toBe('$250,000')
    expect(plainValue('limit', 6)).toBe('6')
    expect(plainValue('commitments_due', [{ label: 'University tuition', amount: 48000, due_date: '2027-08-15' }])).toBe('University tuition, $48,000, 15 Aug 2027')
    expect(plainValue('commitments_due', [])).toBe('none')
  })

  it('writes dates, rates and yes or no', () => {
    expect(plainValue('record_reviewed_on', '2026-07-08')).toBe('8 Jul 2026')
    expect(plainValue('fee_pct', 0.005)).toBe('0.5%')
    expect(plainValue('on_shelf', false)).toBe('no')
  })

  it('turns tool arguments into a phrase', () => {
    expect(plainArgs({ household_id: 'HH-0007', invest_amount: 180000, portfolio_id: 'MP-BAL', note: null })).toBe(
      'household HH-0007, invest amount $180,000, portfolio Balanced Growth',
    )
  })

  it('keeps record ids, internal keys and long text out of the phrase', () => {
    expect(plainArgs({ refs: ['banking:totals:HH-0007:liquid_cash'], text: 'Liquid cash is $214,000, reviewed on 2026-07-08.', inferred: false })).toBe(
      'cites 1 record, \u201cLiquid cash is $214,000, reviewed on 8 Jul 2026.\u201d',
    )
    expect(plainArgs({ refs: ['a', 'b'], text: 'An estimate.', inferred: true })).toBe('cites 2 records, \u201cAn estimate.\u201d, marked as inferred')
    expect(plainArgs({ kind: 'invest_cash', amount: 180000, rationale: [{ refs: ['a'], text: 'One.', inferred: false }, { refs: ['b'], text: 'Two.', inferred: false }] })).toBe(
      'invest idle cash, amount $180,000, rationale of 2 sentences',
    )
    expect(plainArgs({ plan_id: 'PLAN-0007-1', version: 1, body_markdown: '3092 characters', idempotency_key: 'PLAN-0007-1:v1:plan' })).toBe(
      'plan PLAN-0007-1, version 1, document of 3092 characters',
    )
  })

  it('names rules and keys in words', () => {
    expect(ruleName('R3-cash-floor')).toBe('cash-floor rule')
    expect(ruleName('R9-new-thing')).toBe('new-thing rule')
    expect(words('liquid_cash')).toBe('Liquid cash')
  })
})

describe('rule facts on the Checks tab and rule parameters on the Controls screen', () => {
  const line = (key: string, value: unknown) => `${factLabel(key)}: ${factValue(key, value)}`

  it('labels a fact in plain words, with its unit', () => {
    expect(line('age_days', 160)).toBe('Record age: 160 days')
    expect(line('max_age_days', 365)).toBe('Oldest record allowed: 365 days')
    expect(line('min_investment', 10000)).toBe('Minimum investment: $10,000')
    expect(line('estimated_held_away', 60000)).toBe('Estimated held elsewhere: $60,000')
    expect(line('months_of_spending', 6)).toBe('Spending kept in cash: 6 months')
    expect(line('token_lifetime_seconds', 600)).toBe('Approval token lasts: 10 min')
    expect(line('kyc_reviewed_on', '2026-07-08')).toBe('Customer record reviewed on: 8 Jul 2026')
    expect(line('on_shelf', true)).toBe('On the approved shelf: yes')
  })

  it('never shows a raw enum value or a user id', () => {
    expect(line('kind', 'invest_cash')).toBe('Kind: invest idle cash')
    expect(line('kind', 'consolidate_held_away')).toBe('Kind: discuss money held elsewhere')
    expect(line('lane', 'full_review')).toBe('Lane: Full review')
    expect(line('approver_id', 'advisor-1')).toBe('Approver: Maya Okafor')
    expect(line('agent', 'agent:planner')).toBe('Caller: Planner agent')
    expect(line('what', 'tool_call')).toBe('Counted: tool calls')
    expect(line('some_new_fact', 'needs_data')).toBe('Some new fact: needs data')
  })

  it('writes a list of small records with the same units', () => {
    expect(line('commitments_due', [{ label: 'University tuition for Tobi', amount: 48000, due_date: '2027-08-15' }])).toBe('Commitments due: University tuition for Tobi, $48,000, 15 Aug 2027')
    expect(line('maturing_deposits', [{ balance: 85000, account_id: 'ACC-00028', maturity_date: '2027-01-20' }])).toBe('Maturing deposits: $85,000, ACC-00028, 20 Jan 2027')
    expect(line('risk_order', ['conservative', 'balanced', 'growth'])).toBe('Risk bands, lowest first: conservative; balanced; growth')
    expect(line('commitments_due', [])).toBe('Commitments due: none')
  })
})

describe('wording that matches the app', () => {
  it('does not speak of a sign-in, because there is none', () => {
    expect(actorLabel('user')).toBe('A person using the app')
    expect(withoutSignIn('A signed-in person has a read-only scope for the screens.')).toBe('A person using the app has a read-only scope for the screens.')
    expect(withoutSignIn('The insight scan, the Ask agent and signed-in people read across the whole book.')).toBe('The insight scan, the Ask agent and people using the app read across the whole book.')
    expect(withoutSignIn('A signed-in advisor or supervisor. Reads the records the screens show. Read only.')).toBe('An advisor or supervisor using the app. Reads the records the screens show. Read only.')
    expect(withoutSignIn('A draft is released only with a signed approval token.')).toBe('A draft is released only with a signed approval token.')
  })

  it('names a portfolio, not its id', () => {
    expect(namePortfolios('Invest $180,000 in MP-BAL')).toBe('Invest $180,000 in Balanced Growth')
    expect(namePortfolios('Reinvest the maturing $50,000 deposit in MP-CON')).toBe('Reinvest the maturing $50,000 deposit in Conservative Income')
    expect(namePortfolios('Invest $105,000 in Balanced Growth')).toBe('Invest $105,000 in Balanced Growth')
  })
})

describe('words for what the governance and tooling work added', () => {
  it('names the new rules', () => {
    expect(ruleName('R8-full-review-approver')).toBe('full-review approver rule')
    expect(ruleName('R9-amount-on-record')).toBe('amount-on-record rule')
    expect(ruleName('R10-run-budget')).toBe('run-budget rule')
    expect(ruleName('R11-tools-switched-off')).toBe('kill-switch rule')
    expect(ruleName('R12-run-binding')).toBe('own-run rule')
    expect(ruleName('R13-checked-before-draft')).toBe('checked-before-draft rule')
  })

  it('names the new audit events and what the new rules apply to', () => {
    expect(eventKindLabel('approval.denied')).toBe('Approval refused')
    expect(eventKindLabel('model.denied')).toBe('Model call refused')
    expect(appliesToLabel('approve_plan')).toBe('approving a plan')
    expect(appliesToLabel('spend_budget')).toBe('every tool call and model call by an agent')
    expect(appliesToLabel('bind_to_run')).toBe('a tool call that names a household or a plan')
    expect(appliesToLabel('create_draft')).toBe('creating a draft')
  })

  it('names the tools that run inside the app, and lists tools in a sentence', () => {
    expect(toolLabel('catalogue.find_tools')).toBe('Look up tools')
    expect(toolLabel('plan.finish')).toBe('Finish the plan')
    expect(toolLabel('book.get_plan')).toBe('Read the stored plan')
    expect(toolList(['planning.project_plan'])).toBe('Run a projection')
    expect(toolList(['planning.project_plan', 'profile.get_profile', 'banking.get_accounts'])).toBe('Run a projection, read the customer profile and read the accounts')
  })
})

describe('the refusal sentence', () => {
  const refusal: RuleResult = {
    rule_id: 'R3-cash-floor',
    rule_version: '1',
    title: 'Cash stays above the floor',
    outcome: 'deny',
    message: 'This would leave $34,000 against a floor of $106,800.',
    facts: {},
    max_allowed: 107200,
  }

  it('reads as the brief asks', () => {
    expect(refusalSentence(refusal)).toBe(
      'Refused by the cash-floor rule: this would leave $34,000 against a floor of $106,800. Most allowed: $107,200.',
    )
  })

  it('does not repeat the most allowed when the message already has it', () => {
    const said = { ...refusal, message: 'Too much. Most allowed $107,200' }
    expect(refusalSentence(said)).toBe('Refused by the cash-floor rule: too much. Most allowed $107,200.')
  })

  it('keeps the capital on a name', () => {
    const named = { ...refusal, max_allowed: null, message: 'Long-Term Growth is a growth portfolio.' }
    expect(refusalSentence(named)).toBe('Refused by the cash-floor rule: Long-Term Growth is a growth portfolio.')
  })

  it('builds the cash-floor sentence from the rule\u2019s own numbers', () => {
    const real = {
      ...refusal,
      message: 'Investing $180,000 would leave $34,000 in cash. The floor is $106,800: 6 months of spending ($58,800). The most that can be invested is $107,200.',
      facts: { amount: 180000, cash_after: 34000, cash_floor: 106800 },
    }
    expect(refusalSentence(real)).toBe(
      'Refused by the cash-floor rule: this would leave $34,000 against a floor of $106,800. Most allowed: $107,200.',
    )
  })

  it('rewrites dates in a rule message and does not repeat the limit', () => {
    const stale = { ...refusal, rule_id: 'R1-record-fresh', max_allowed: null, message: 'The customer record was last reviewed on 2025-06-02, 561 days ago.' }
    expect(refusalSentence(stale)).toBe('Refused by the record-freshness rule: the customer record was last reviewed on 2 Jun 2025, 561 days ago.')
    const invested = { ...refusal, rule_id: 'R9-other', message: 'The most that can be invested is $107,200.' }
    expect(refusalSentence(invested)).toBe('Refused by the other rule: the most that can be invested is $107,200.')
  })

  it('leaves the amount out when the rule has none', () => {
    expect(refusalSentence({ ...refusal, max_allowed: null })).toBe(
      'Refused by the cash-floor rule: this would leave $34,000 against a floor of $106,800.',
    )
  })
})
