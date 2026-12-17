import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import type { PlanSummary } from '../../api/types'
import { HouseholdPlans, decisionLine, plansToList } from './Plans'

const plan = (plan_id: string, status: PlanSummary['status'], more: Partial<PlanSummary> = {}): PlanSummary => ({
  plan_id,
  status,
  lane: 'fast',
  headline: 'Invest $105,000 in Balanced Growth',
  version: 1,
  created_at: '2026-12-15T02:10:00Z',
  decided_at: null,
  ...more,
})

const second = plan('PLAN-0007-2', 'ready', { created_at: '2026-12-16T21:30:00Z' })
const first = plan('PLAN-0007-1', 'released', { decided_at: '2026-12-16T21:25:00Z' })

describe("a household's plans", () => {
  it('lists nothing more when the only plan is the one the page already opens', () => {
    expect(plansToList([first], 'PLAN-0007-1')).toEqual([])
    expect(plansToList([], null)).toEqual([])
    expect(renderToStaticMarkup(createElement(MemoryRouter, null, createElement(HouseholdPlans, { plans: [first], current: 'PLAN-0007-1' })))).toBe('')
  })

  it('keeps the earlier approved plan reachable after a second run', () => {
    expect(plansToList([second, first], 'PLAN-0007-2')).toEqual([second, first])
    const html = renderToStaticMarkup(createElement(MemoryRouter, null, createElement(HouseholdPlans, { plans: [second, first], current: 'PLAN-0007-2' })))
    expect(html).toContain('href="/plans/PLAN-0007-1"')
    expect(html).toContain('href="/plans/PLAN-0007-2"')
    expect(html).toContain('Earlier plan')
    expect(html).toContain('In the queue')
    expect(html).toContain('Each run makes a new plan.')
    expect(html).not.toMatch(/new version/i)
    expect(html.indexOf('PLAN-0007-2')).toBeLessThan(html.indexOf('PLAN-0007-1')) // newest first
  })

  it('says when an earlier plan was decided', () => {
    expect(decisionLine(first)).toMatch(/^on 1[67] Dec 2026, \d\d:25$/)
    expect(decisionLine(plan('PLAN-0031-1', 'rejected', { decided_at: '2026-12-16T21:25:00Z' }))).toMatch(/^on /)
    expect(decisionLine(second)).toBe('')
    expect(decisionLine(plan('PLAN-0007-3', 'ready', { decided_at: '2026-12-16T21:25:00Z' }))).toBe('')
  })
})
