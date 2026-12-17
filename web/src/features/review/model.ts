// Small pure helpers for the review screen: what is selected, what is flagged,
// and how the advisor's edits become the API's Edit list.

import type { ApproveRequest, AuditEvent, Edit, Plan, Recommendation, RuleResult, User } from '../../api/types'
import { money, tidy } from '../../lib/format'
import { namePortfolios, recommendationKindLabel } from '../../lib/labels'
import { portfolioName } from '../../lib/shelf'

/** The sentence, line or refusal whose records the side panel is showing. */
export interface Selection {
  key: string
  quote: string
  refs: string[]
  /** One record to bring forward, when a citation number was pressed. */
  focus?: string
}

export interface Flag {
  /** Where "Show me" goes. */
  key: string
  /** Every place on the screen that counts as opening this item. */
  keys: string[]
  kind: 'inferred' | 'refusal' | 'question'
  label: string
}

/**
 * Items the advisor must open before approving: each inference, each refusal
 * and each open question. One inference can appear in several places (the
 * summary, the balance sheet, a rationale). It is one item, and opening any of
 * those places opens it.
 */
export function flaggedItems(plan: Plan): Flag[] {
  const flags: Flag[] = []
  const inferences = new Map<string, Flag>()
  const inferred = (key: string, label: string, refs: string[]) => {
    const signature = [...refs].sort().join('|') || key
    const known = inferences.get(signature)
    if (known) {
      known.keys.push(key)
      return
    }
    const flag: Flag = { key, keys: [key], kind: 'inferred', label }
    inferences.set(signature, flag)
    flags.push(flag)
  }
  plan.summary.filter((s) => s.inferred).forEach((s) => inferred(`s:${s.statement_id}`, s.text, s.refs))
  plan.balance_sheet?.lines.forEach((l, i) => {
    if (l.inferred) inferred(`l:${i}`, `${l.label}: ${money(l.amount)}`, l.refs)
  })
  plan.findings.filter((s) => s.inferred).forEach((s) => inferred(`s:${s.statement_id}`, s.text, s.refs))
  plan.recommendations.forEach((r) => {
    r.rationale.filter((s) => s.inferred).forEach((s) => inferred(`s:${s.statement_id}`, s.text, s.refs))
    r.denied_attempts.forEach((d, i) => {
      const key = `d:${r.recommendation_id}:${i}`
      flags.push({ key, keys: [key], kind: 'refusal', label: `${d.title}. ${d.message}` })
    })
  })
  plan.open_questions.forEach((q) => {
    const key = `s:${q.statement_id}`
    flags.push({ key, keys: [key], kind: 'question', label: q.text })
  })
  return flags
}

export function isOpened(flag: Flag, opened: Set<string>): boolean {
  return flag.keys.some((k) => opened.has(k))
}

export interface Draft {
  amount?: number
  portfolio_id?: string
  remove?: boolean
}

export type Drafts = Record<string, Draft>

export function toEdits(plan: Plan, drafts: Drafts): Edit[] {
  const edits: Edit[] = []
  for (const rec of plan.recommendations) {
    const d = drafts[rec.recommendation_id]
    if (!d) continue
    if (d.remove) {
      edits.push({ recommendation_id: rec.recommendation_id, field: 'remove', old: null, new: null })
      continue
    }
    if (d.amount != null && d.amount !== rec.amount) edits.push({ recommendation_id: rec.recommendation_id, field: 'amount', old: rec.amount, new: d.amount })
    if (d.portfolio_id != null && d.portfolio_id !== rec.portfolio_id) {
      edits.push({ recommendation_id: rec.recommendation_id, field: 'portfolio_id', old: rec.portfolio_id, new: d.portfolio_id })
    }
  }
  return edits
}

export function describeEdit(edit: Edit, recs: Recommendation[]): string {
  const rec = recs.find((r) => r.recommendation_id === edit.recommendation_id)
  const what = rec ? recommendationKindLabel[rec.kind] : 'Recommendation'
  if (edit.field === 'remove') return `${what}: removed`
  if (edit.field === 'amount') return `${what}: amount ${money(Number(edit.old))} changed to ${money(Number(edit.new))}`
  return `${what}: portfolio ${portfolioName(String(edit.old))} changed to ${portfolioName(String(edit.new))}`
}

/** A proposal as the audit event of its refusal records it. */
export interface Proposal {
  kind?: string | null
  title?: string | null
  amount?: number | null
  portfolio_id?: string | null
}

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v)
const text = (v: unknown): string | null => (typeof v === 'string' && v.trim() ? v : null)
const INVESTS = new Set(['invest_cash', 'reinvest_maturing_cd'])

/**
 * A full title for an earlier, refused proposal, such as "Invest $110,000 in
 * Long-Term Growth". A plan keeps the rule result of each refusal, not the
 * proposal, so the best source is the proposal on the refusal's audit event:
 * pass it when the screen has it (see `refusedProposals`). Without it the
 * title is built from the rule's own facts and says only what they say.
 */
export function refusedProposal(result: RuleResult, proposal?: Proposal | null): string {
  const facts = result.facts ?? {}
  const given = text(proposal?.title) ?? text(facts.proposal_title)
  if (given) return namePortfolios(tidy(given))
  const amount = [proposal?.amount, facts.proposed_amount, facts.amount, facts.invest_amount].find((v): v is number => typeof v === 'number')
  const id = text(proposal?.portfolio_id) ?? text(facts.portfolio_id)
  const portfolio = text(facts.portfolio_name) ?? text(facts.portfolio) ?? (id ? portfolioName(id) : null)
  const kind = text(proposal?.kind) ?? text(facts.kind)
  const kindLabel = kind ? (recommendationKindLabel as Record<string, string>)[kind] : undefined
  // A kind that moves no money into a portfolio is named by its kind.
  if (kind && !INVESTS.has(kind)) return kindLabel ?? 'An earlier proposal'
  if (amount != null && portfolio) return `Invest ${money(amount)} in ${portfolio}`
  if (amount != null) return `Invest ${money(amount)}`
  if (portfolio) return `Invest in ${portfolio}`
  return kindLabel ?? 'An earlier proposal'
}

/**
 * The proposal behind each refusal of a plan, read from the plan's audit
 * events. The lookup is by rule and message, which is what a plan keeps of a
 * refusal. Where two different proposals were refused in the same words, the
 * lookup gives nothing, so a title is never taken from the wrong proposal.
 */
export function refusedProposals(events: AuditEvent[]): (result: RuleResult) => Proposal | undefined {
  const found = new Map<string, Proposal | null>()
  for (const e of events) {
    const p = e.payload
    if (e.kind !== 'recommendation.denied' || !isRecord(p.proposal) || typeof p.rule_id !== 'string' || typeof p.message !== 'string') continue
    const key = `${p.rule_id}|${p.message}`
    const proposal = p.proposal as Proposal
    const known = found.get(key)
    if (known === undefined) found.set(key, proposal)
    else if (known && (known.title !== proposal.title || known.amount !== proposal.amount || known.portfolio_id !== proposal.portfolio_id)) found.set(key, null)
  }
  return (result) => found.get(`${result.rule_id}|${result.message}`) ?? undefined
}

/** The drafts of the plan as it is on screen. An approval names them, so it is for exactly what was shown. */
export function draftIds(plan: Plan): string[] {
  return [plan.draft_id, plan.invite_draft_id].filter((id): id is string => id != null)
}

/**
 * The approve request. It carries the plan version and the draft ids that were
 * on screen. If the stored plan is a different one, the server refuses.
 */
export function approveRequest(plan: Plan, edits: Edit[], note: string, reviewSeconds: number, openedRefs: string[]): ApproveRequest {
  return {
    plan_version: plan.version,
    draft_ids: draftIds(plan),
    reason: note.trim() || null,
    edits,
    review_seconds: reviewSeconds,
    opened_refs: openedRefs,
  }
}

export interface Approver {
  /** True when the plan is in full review, which only a supervisor may approve. */
  needsSupervisor: boolean
  /** True when the person acting now may approve this plan as it stands. */
  mayApprove: boolean
}

/**
 * Who may approve. The server decides (rule R8). The screen says so before
 * the click, so an advisor is not led to a refusal.
 */
export function approver(plan: Plan, user: User | undefined): Approver {
  const needsSupervisor = plan.lane === 'full_review'
  return { needsSupervisor, mayApprove: !needsSupervisor || user?.role === 'supervisor' }
}

/** How a dropped statement left the plan: by a check in code, or by the checker agent. */
export function droppedBy(reason: string): 'code' | 'checker' {
  // The reasons the code checks write, from backend/fullbook/governance/evidence.py and the release step.
  const byCode = /^no evidence cited|never read|not in the cited evidence|gave no verdict|before the advisor's edit/i
  return byCode.test(reason) ? 'code' : 'checker'
}
