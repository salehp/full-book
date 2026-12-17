import { describe, expect, it } from 'vitest'
import type { AuditEvent, Plan, RuleResult } from '../../api/types'
import { mockApi } from '../../mock/server'
import { ruleResultsIn } from '../../lib/events'
import { droppedBy, flaggedItems, isOpened, refusedProposal, refusedProposals, toEdits } from './model'

describe('flagged items', () => {
  it('counts one inference once, however many places show it', async () => {
    const { plan } = await mockApi.plan('PLAN-0007-1')
    const flags = flaggedItems(plan)
    expect(flags.map((f) => f.kind)).toEqual(['inferred', 'refusal', 'question', 'question', 'question'])
    // The held-away estimate is in the summary, the balance sheet and a rationale.
    expect(flags[0]?.keys).toHaveLength(3)
    expect(isOpened(flags[0]!, new Set([flags[0]!.keys[2]!]))).toBe(true)
    expect(isOpened(flags[1]!, new Set([flags[0]!.keys[0]!]))).toBe(false)
  })
})

describe('edits', () => {
  it('sends only what the advisor changed', async () => {
    const { plan } = await mockApi.plan('PLAN-0007-1')
    const [first, second] = plan.recommendations
    expect(toEdits(plan, {})).toEqual([])
    expect(toEdits(plan, { [first!.recommendation_id]: { amount: 105000, portfolio_id: 'MP-BAL' } })).toEqual([])
    expect(toEdits(plan, { [first!.recommendation_id]: { amount: 100000 }, [second!.recommendation_id]: { remove: true } })).toEqual([
      { recommendation_id: first!.recommendation_id, field: 'amount', old: 105000, new: 100000 },
      { recommendation_id: second!.recommendation_id, field: 'remove', old: null, new: null },
    ])
  })
})

describe('reading rule results', () => {
  const result = { rule_id: 'R3-cash-floor', rule_version: '1', title: 't', outcome: 'deny', message: 'm' }

  it('finds rule results wherever an event payload keeps them', () => {
    expect(ruleResultsIn({ results: [result] })).toHaveLength(1)
    expect(ruleResultsIn({ rule_result: result })).toHaveLength(1)
    expect(ruleResultsIn({ decision: { allowed: false, results: [result, result] } })).toHaveLength(2)
    expect(ruleResultsIn({ tool: 'x', arguments: { a: 1 } })).toEqual([])
    // The backend writes a refusal flat on the payload.
    expect(ruleResultsIn({ rule_id: 'R3-cash-floor', rule_version: '1.0', message: 'm' })).toMatchObject([{ outcome: 'deny', title: 'cash-floor rule' }])
  })

  const base = { ...result, facts: {}, max_allowed: null } as RuleResult

  it('describes a refused proposal from the facts it has, as a title', () => {
    expect(refusedProposal({ ...base, facts: { amount: 180000 } })).toBe('Invest $180,000')
    expect(refusedProposal({ ...base, facts: { portfolio_name: 'Long-Term Growth', portfolio_id: 'MP-GRO' } })).toBe('Invest in Long-Term Growth')
    expect(refusedProposal({ ...base, facts: { amount: 110000, portfolio_id: 'MP-GRO' } })).toBe('Invest $110,000 in Long-Term Growth')
    expect(refusedProposal({ ...base, facts: { kind: 'invest_cash' } })).toBe('Invest idle cash')
    expect(refusedProposal({ ...base, facts: { kind: 'consolidate_held_away', amount: 60000 } })).toBe('Discuss money held elsewhere')
    expect(refusedProposal(base)).toBe('An earlier proposal')
  })

  it('gives a refused proposal its full title when the proposal is known', () => {
    // The three refusals a person meets in the seeded queue: by the cash floor, by suitability, and by an out-of-date record.
    expect(refusedProposal({ ...base, facts: { amount: 180000 } }, { kind: 'invest_cash', title: 'Invest $180,000 in MP-BAL', amount: 180000, portfolio_id: 'MP-BAL' })).toBe('Invest $180,000 in Balanced Growth')
    expect(refusedProposal({ ...base, facts: { portfolio_name: 'Long-Term Growth' } }, { kind: 'invest_cash', title: 'Invest $110,000 in MP-GRO', amount: 110000, portfolio_id: 'MP-GRO' })).toBe('Invest $110,000 in Long-Term Growth')
    expect(refusedProposal(base, { kind: 'invest_cash', title: 'Invest $130,000 in MP-BAL', amount: 130000, portfolio_id: 'MP-BAL' })).toBe('Invest $130,000 in Balanced Growth')
    // A proposal with no title still gets one from its parts.
    expect(refusedProposal(base, { kind: 'invest_cash', amount: 130000, portfolio_id: 'MP-BAL' })).toBe('Invest $130,000 in Balanced Growth')
  })

  it('finds the proposal behind a refusal in the plan\u2019s audit events', () => {
    let id = 0
    const denied = (rule_id: string, message: string, proposal: Record<string, unknown>): AuditEvent =>
      ({ event_id: ++id, kind: 'recommendation.denied', payload: { rule_id, message, proposal } }) as unknown as AuditEvent
    const stale = 'The customer record was last reviewed on 2025-06-02, 561 days ago.'
    const unsuitable = 'Long-Term Growth is a growth portfolio. The customer\u2019s risk tolerance on record is conservative.'
    const proposalOf = refusedProposals([
      denied('R1-record-fresh', stale, { kind: 'invest_cash', title: 'Invest $130,000 in MP-BAL', amount: 130000, portfolio_id: 'MP-BAL' }),
      denied('R2-shelf-and-suitability', unsuitable, { kind: 'invest_cash', title: 'Invest $110,000 in MP-GRO', amount: 110000, portfolio_id: 'MP-GRO' }),
      denied('R2-shelf-and-suitability', unsuitable, { kind: 'invest_cash', title: 'Invest $90,000 in MP-GRO', amount: 90000, portfolio_id: 'MP-GRO' }),
    ])
    const attempt = { ...base, rule_id: 'R1-record-fresh', message: stale }
    expect(refusedProposal(attempt, proposalOf(attempt))).toBe('Invest $130,000 in Balanced Growth')
    // Two different proposals refused in the same words: the lookup does not guess which one this was.
    const twice = { ...base, rule_id: 'R2-shelf-and-suitability', message: unsuitable, facts: { portfolio_name: 'Long-Term Growth' } }
    expect(proposalOf(twice)).toBeUndefined()
    expect(refusedProposal(twice, proposalOf(twice))).toBe('Invest in Long-Term Growth')
    expect(proposalOf({ ...base, message: 'Something else.' })).toBeUndefined()
  })

  it('keeps the plan type honest', () => {
    const plan = { summary: [], findings: [], recommendations: [], open_questions: [], balance_sheet: null } as unknown as Plan
    expect(flaggedItems(plan)).toEqual([])
  })
})

describe('dropped statements', () => {
  it('says whether a check in code or the checker model dropped the sentence', () => {
    // The reasons the backend's code checks write.
    expect(droppedBy('quotes a figure that is not in the cited evidence: $560,000')).toBe('code')
    expect(droppedBy('no evidence cited')).toBe('code')
    expect(droppedBy('cites a record this run never read: banking:account:X')).toBe('code')
    expect(droppedBy('the checker gave no verdict on it, so it is treated as not confirmed')).toBe('code')
    expect(droppedBy("written for the proposal before the advisor's edit")).toBe('code')
    // Anything else is the checker model's own reason.
    expect(droppedBy('The record shows the deposit, not what it is for.')).toBe('checker')
  })
})
