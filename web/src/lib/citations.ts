// Citation numbers for a plan. A record gets one number the first time it is
// cited, reading the plan top to bottom, and keeps it everywhere after that.

import type { Plan } from '../api/types'

export interface CitationIndex {
  /** Evidence refs in the order they are first cited. */
  order: string[]
  numberOf: (ref: string) => number | undefined
}

export function buildCitationIndex(plan: Plan): CitationIndex {
  const numbers = new Map<string, number>()
  const add = (refs: string[]) => {
    for (const ref of refs) {
      if (!numbers.has(ref)) numbers.set(ref, numbers.size + 1)
    }
  }
  plan.summary.forEach((s) => add(s.refs))
  plan.balance_sheet?.lines.forEach((l) => add(l.refs))
  plan.findings.forEach((s) => add(s.refs))
  plan.recommendations.forEach((r) => r.rationale.forEach((s) => add(s.refs)))
  plan.open_questions.forEach((s) => add(s.refs))
  // Dropped statements are not numbered. They never reached the plan.
  return { order: [...numbers.keys()], numberOf: (ref) => numbers.get(ref) }
}

export type AnswerPart = { type: 'text'; text: string } | { type: 'cite'; number: number }

/** Split answer text on its [1], [2] marks. A mark with no source stays as text. */
export function splitCitations(text: string, citationCount: number): AnswerPart[] {
  const out: AnswerPart[] = []
  const pattern = /\[(\d+)\]/g
  let last = 0
  for (const match of text.matchAll(pattern)) {
    const n = Number(match[1])
    if (n < 1 || n > citationCount) continue
    const before = text.slice(last, match.index)
    if (before) out.push({ type: 'text', text: before })
    out.push({ type: 'cite', number: n })
    last = match.index + match[0].length
  }
  const rest = text.slice(last)
  if (rest) out.push({ type: 'text', text: rest })
  return out
}
