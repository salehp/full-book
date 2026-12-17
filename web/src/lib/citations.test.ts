import { describe, expect, it } from 'vitest'
import type { Plan, Statement } from '../api/types'
import { buildCitationIndex, splitCitations } from './citations'

const say = (id: string, refs: string[], section: Statement['section'] = 'summary'): Statement => ({
  statement_id: id,
  text: id,
  refs,
  inferred: false,
  section,
})

const plan = {
  summary: [say('s1', ['a', 'b']), say('s2', ['b', 'c'])],
  balance_sheet: { lines: [{ label: 'Cash', amount: 1, refs: ['a', 'd'], inferred: false }] },
  findings: [say('f1', ['e', 'a'], 'finding')],
  recommendations: [{ rationale: [say('r1', ['f', 'c'], 'rationale')] }, { rationale: [say('r2', ['g'], 'rationale')] }],
  open_questions: [say('q1', ['h', 'b'], 'question')],
  dropped_statements: [{ statement: say('d1', ['z']), reason: 'No evidence cited.' }],
} as unknown as Plan

describe('citation numbering', () => {
  const index = buildCitationIndex(plan)

  it('numbers records in the order the plan first cites them', () => {
    expect(index.order).toEqual(['a', 'b', 'c', 'd', 'e', 'f', 'g', 'h'])
    expect(index.numberOf('a')).toBe(1)
    expect(index.numberOf('d')).toBe(4)
    expect(index.numberOf('h')).toBe(8)
  })

  it('gives a record the same number every time it is cited', () => {
    expect(index.numberOf('b')).toBe(2)
    expect(index.order.filter((r) => r === 'b')).toHaveLength(1)
  })

  it('does not number records that only a dropped statement cites', () => {
    expect(index.numberOf('z')).toBeUndefined()
  })

  it('copes with a plan that has no balance sheet', () => {
    const bare = buildCitationIndex({ ...plan, balance_sheet: null })
    expect(bare.order).toEqual(['a', 'b', 'c', 'e', 'f', 'g', 'h'])
  })
})

describe('citation marks in answers', () => {
  it('splits text on its numbered marks', () => {
    expect(splitCitations('Cash is $214,000 [1]. Spending is $9,800 [2].', 2)).toEqual([
      { type: 'text', text: 'Cash is $214,000 ' },
      { type: 'cite', number: 1 },
      { type: 'text', text: '. Spending is $9,800 ' },
      { type: 'cite', number: 2 },
      { type: 'text', text: '.' },
    ])
  })

  it('leaves a mark alone when there is no source with that number', () => {
    expect(splitCitations('See [3] and [0].', 2)).toEqual([{ type: 'text', text: 'See [3] and [0].' }])
  })
})
