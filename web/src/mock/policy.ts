// Mock-mode copy of the policy decisions, so edits and approvals can be refused
// on screen with no backend. The real rules live in backend/fullbook/governance.
// This file copies their order, wording and fact names for the rules a screen
// can trigger, and is only used when VITE_MOCK=1.
//
// The Controls screen does not use a copy: controls.json is written by the
// backend (`make types`), and a backend test fails when it is out of date.

import type { ControlsView, Lane, RecommendationKind, RuleResult, User } from '../api/types'
import { daysBetween } from '../lib/format'
import { AS_OF, portfolio, type Household } from './book'
import controls from './controls.json'

const VERSION = '1.0'
const ORDER = ['conservative', 'balanced', 'growth']
export const LARGE_AMOUNT = 250000

export interface Proposal {
  kind: RecommendationKind
  amount: number | null
  portfolioId: string | null
}

const TITLES = {
  R1: 'Customer record is up to date',
  R2: 'Product is on the shelf and suits the customer',
  R3: 'Enough cash stays in the bank',
  R4: 'No outreach to customers who opted out',
  R5: 'A person approved this plan version',
  R6: 'Agents only call the tools in their scope',
  R7: 'Large amounts get a full review',
  R8: 'Full review needs a supervisor',
  R9: 'The amount fits the kind and the records',
}

const IDS = {
  R1: 'R1-record-fresh',
  R2: 'R2-shelf-and-suitability',
  R3: 'R3-cash-floor',
  R4: 'R4-no-outreach-if-opted-out',
  R5: 'R5-approval-token',
  R6: 'R6-tool-scope',
  R7: 'R7-large-amount',
  R8: 'R8-full-review-approver',
  R9: 'R9-amount-on-record',
}

// The version of the rule file, as backend/fullbook/governance/rules/rules.yaml has it.
export const RULEBOOK_VERSION = '2026.12.15-4'

function result(
  rule: keyof typeof IDS,
  outcome: RuleResult['outcome'],
  message: string,
  facts: Record<string, unknown>,
  max_allowed: number | null = null,
): RuleResult {
  return { rule_id: IDS[rule], rule_version: VERSION, title: TITLES[rule], outcome, message, facts, max_allowed }
}

// The backend writes whole dollars as $105,000 and dates as ISO days in its
// messages. The mock writes them the same way, so the screens are tested
// against the text they will really get.
const usd = (n: number) => `$${Math.round(n).toLocaleString('en-US')}`

/**
 * The rules that apply to a proposal, in the backend's order: R1, R9, R2, R3, R7.
 * As in the backend, checking stops at the first refusal.
 */
export function decide(h: Household, p: Proposal): RuleResult[] {
  const out: RuleResult[] = []
  const refused = () => out.at(-1)?.outcome === 'deny'
  const age = daysBetween(h.spec.kyc, AS_OF)

  if (p.kind !== 'request_data') {
    const facts = { kyc_reviewed_on: h.spec.kyc, as_of_date: AS_OF, age_days: age, max_age_days: 365, evidence_refs: [h.refs.kyc] }
    out.push(
      age > 365
        ? result('R1', 'deny', `The customer record was last reviewed on ${h.spec.kyc}, ${age} days ago. A record older than 365 days must be refreshed first. Only a request for updated details can be made.`, facts)
        : result('R1', 'allow', `The customer record was reviewed on ${h.spec.kyc}, ${age} days ago.`, facts),
    )
    if (refused()) return out
  }

  // R9: the amount must fit the kind, and a reinvestment may not be more than the deposit that matures.
  {
    const needsAmount = p.kind === 'invest_cash' || p.kind === 'reinvest_maturing_cd'
    const facts: Record<string, unknown> = { kind: p.kind, amount: p.amount }
    const deposit = h.spec.cd?.amount ?? null
    if (needsAmount && (p.amount == null || !(p.amount > 0))) {
      out.push(result('R9', 'deny', 'An amount above zero is needed.', facts))
    } else if (p.kind === 'reinvest_maturing_cd' && p.amount != null && deposit != null && p.amount > deposit) {
      out.push(result('R9', 'deny', `${usd(p.amount)} is more than the ${usd(deposit)} on deposit that matures within 60 days.`, { ...facts, maturing_total: deposit }, deposit))
    } else {
      out.push(result('R9', 'allow', needsAmount ? `${usd(p.amount ?? 0)} is an amount the records support.` : 'This kind of recommendation carries no amount the records must support.', facts))
    }
    if (refused()) return out
  }

  if (p.portfolioId) {
    const pf = portfolio(p.portfolioId)
    if (!pf) {
      out.push(result('R2', 'deny', `${p.portfolioId} is not a portfolio the bank offers.`, { portfolio_id: p.portfolioId }))
      return out
    }
    const facts = {
      portfolio_id: pf.portfolio_id,
      portfolio_name: pf.name,
      portfolio_risk_band: pf.risk_band,
      on_shelf: pf.on_shelf,
      risk_tolerance: h.spec.risk,
      evidence_refs: [`products:portfolio:${pf.portfolio_id}`, h.refs.risk],
    }
    if (!pf.on_shelf) {
      out.push(result('R2', 'deny', `${pf.name} (${pf.portfolio_id}) is not on the approved shelf.`, facts))
    } else if (ORDER.indexOf(pf.risk_band) > ORDER.indexOf(h.spec.risk)) {
      out.push(result('R2', 'deny', `${pf.name} is a ${pf.risk_band} portfolio. The customer's risk tolerance on record is ${h.spec.risk}.`, facts))
    } else {
      out.push(result('R2', 'allow', `${pf.name} is on the shelf and within the customer's ${h.spec.risk} risk tolerance.`, facts))
    }
    if (refused()) return out
  }

  if (p.kind === 'invest_cash') {
    const due = h.profile.commitments.filter((c) => daysBetween(AS_OF, c.due_date) >= 0 && daysBetween(AS_OF, c.due_date) <= 365)
    const reserve = 6 * h.facts.spending
    const facts: Record<string, unknown> = {
      amount: p.amount,
      liquid_cash: h.facts.liquid,
      monthly_spending: h.facts.spending,
      months_of_spending: 6,
      spending_reserve: reserve,
      commitments_due: due.map((c) => ({ label: c.label, amount: c.amount, due_date: c.due_date })),
      commitments_total: h.facts.commitmentsDue,
      cash_floor: h.facts.floor,
      max_allowed: h.facts.maxInvest,
      evidence_refs: [h.refs.liquid, h.refs.spending, ...h.refs.commitments],
    }
    const floorText = `6 months of spending (${usd(reserve)})${due.length ? ` plus ${usd(h.facts.commitmentsDue)} of commitments due within 12 months` : ''}`
    if (p.amount == null || p.amount <= 0) {
      out.push(result('R3', 'deny', 'An amount above zero is needed to invest cash.', facts, h.facts.maxInvest))
      return out
    }
    const after = h.facts.liquid - p.amount
    facts.cash_after = after
    out.push(
      after < h.facts.floor
        ? result('R3', 'deny', `Investing ${usd(p.amount)} would leave ${usd(after)} in cash. The floor is ${usd(h.facts.floor)}: ${floorText}. The most that can be invested is ${usd(h.facts.maxInvest)}.`, facts, h.facts.maxInvest)
        : result('R3', 'allow', `Investing ${usd(p.amount)} leaves ${usd(after)} in cash, above the floor of ${usd(h.facts.floor)}: ${floorText}.`, facts, h.facts.maxInvest),
    )
    if (refused()) return out
  }

  if ((p.kind === 'invest_cash' || p.kind === 'reinvest_maturing_cd') && p.amount != null) {
    const facts = { amount: p.amount, review_above: LARGE_AMOUNT }
    out.push(
      p.amount > LARGE_AMOUNT
        ? result('R7', 'review', `${usd(p.amount)} is above ${usd(LARGE_AMOUNT)}, so this plan needs a full review.`, facts)
        : result('R7', 'allow', `${usd(p.amount)} is not above the ${usd(LARGE_AMOUNT)} full-review threshold.`, facts),
    )
  }
  return out
}

export function outreachResult(h: Household): RuleResult {
  const optedOut = h.spec.optOut ?? false
  return result(
    'R4',
    optedOut ? 'deny' : 'allow',
    optedOut ? 'The customer has opted out of marketing contact. No meeting invitation may be drafted.' : 'The customer has not opted out of contact.',
    { marketing_opt_out: optedOut, evidence_refs: [h.refs.consent] },
  )
}

/** Rule R8: a plan in full review can be approved only by a supervisor. */
export function approverResult(planId: string, lane: Lane, user: User): RuleResult {
  const facts = { plan_id: planId, lane, approver_id: user.user_id, approver_role: user.role, required_role: 'supervisor' }
  if (lane === 'full_review' && user.role !== 'supervisor') {
    return result('R8', 'deny', `This plan is in full review. Only a supervisor may approve it. ${user.name} is acting as ${user.role}.`, facts)
  }
  return result(
    'R8',
    'allow',
    lane === 'full_review' ? `This plan is in full review and ${user.name} is acting as ${user.role}.` : `This plan is not in full review, so ${user.name}, ${user.role}, may approve it.`,
    facts,
  )
}

// What GET /api/controls returns, written by the backend. Not a copy kept by hand.
export const CONTROLS = controls as unknown as ControlsView
