import { createElement } from 'react'
import { renderToStaticMarkup } from 'react-dom/server'
import { MemoryRouter } from 'react-router'
import { describe, expect, it } from 'vitest'
import type { AuditEvent } from '../api/types'
import { EventRow } from '../features/audit/EventRow'
import { Moment } from '../features/run/RunPage'
import { acceptedTitles, droppedSentences, eventTitle, isRefusal, isUncheckedModelText, LATER_DROPPED, NOT_YET_CHECKED, PARTLY_DROPPED, uncheckedTags } from './events'

const event = (kind: string, title: string, payload: Record<string, unknown>): AuditEvent => ({
  event_id: 1,
  ts: '2026-12-15T02:05:00Z',
  run_id: 'RUN-0007-1',
  plan_id: null,
  household_id: null,
  actor: 'agent:planner',
  kind,
  title,
  payload,
  duration_ms: null,
  tokens_in: null,
  tokens_out: null,
  cost_usd: null,
  user_id: null,
})

describe('audit event titles', () => {
  it('names a tool in words', () => {
    expect(eventTitle(event('tool.called', 'Called banking.get_accounts', { tool: 'banking.get_accounts' }))).toBe('Read the accounts')
    expect(
      eventTitle(event('tool.result', 'banking.get_accounts returned 2 evidence records', { tool: 'banking.get_accounts', ok: true, evidence_refs: ['a', 'b'] })),
    ).toBe('Read the accounts: returned 2 records')
  })

  it('writes a refusal as a sentence, not a rule id', () => {
    const refused = event('recommendation.denied', 'Refused by R3-cash-floor: Investing $180,000 would leave $34,000 in cash.', {
      rule_id: 'R3-cash-floor',
      message: 'Investing $180,000 would leave $34,000 in cash.',
    })
    expect(eventTitle(refused)).toBe('Refused by the cash-floor rule: investing $180,000 would leave $34,000 in cash.')
  })

  it('keeps the backend title for everything else, with dates rewritten', () => {
    expect(eventTitle(event('finding.added', 'Finding: The record was reviewed on 2026-07-08.', {}))).toBe('Finding: The record was reviewed on 8 Jul 2026.')
    expect(eventTitle(event('tool.called', 'Called a tool', {}))).toBe('Called a tool')
  })

  it('says who could not approve, and which rule refused', () => {
    const result = { rule_id: 'R8-full-review-approver', rule_version: '1.0', title: 'Full review needs a supervisor', outcome: 'deny', message: 'This plan is in full review. Only a supervisor may approve it.', facts: {}, max_allowed: null }
    const refused = event('approval.denied', 'Approval by Maya Okafor refused by R8-full-review-approver: This plan is in full review.', { reason: 'forbidden', user_name: 'Maya Okafor', rule_id: result.rule_id, message: result.message, result })
    expect(eventTitle(refused)).toBe('Maya Okafor could not approve. Refused by the full-review approver rule: this plan is in full review. Only a supervisor may approve it.')
    const stale = event('approval.denied', 'Approval by Maya Okafor refused: This plan has changed.', { reason: 'stale', user_name: 'Maya Okafor', rule_id: null, message: 'This plan has changed since it was opened. Open it again before approving.', result: null })
    expect(eventTitle(stale)).toBe('Maya Okafor could not approve. This plan has changed since it was opened. Open it again before approving.')
  })

  it('says which rule stopped a model call, and names a local tool in words', () => {
    const stopped = event('model.denied', 'Refused a model call by R10-run-budget: This run has used its budget.', { role: 'planner', rule_id: 'R10-run-budget', rule_version: '1.0', message: 'This run has used its budget of 20 model calls for this household. The run is stopped.' })
    expect(eventTitle(stopped)).toBe('Model call stopped. Refused by the run-budget rule: this run has used its budget of 20 model calls for this household. The run is stopped.')
    expect(eventTitle(event('tool.called', 'Called catalogue.find_tools', { tool: 'catalogue.find_tools' }))).toBe('Look up tools')
    expect(eventTitle(event('tool.called', 'Called plan.propose_recommendation', { tool: 'plan.propose_recommendation' }))).toBe('Propose a recommendation')
  })
})

describe('one title for an event, the same on every screen', () => {
  let id = 100
  const row = (kind: string, title: string, payload: Record<string, unknown>, actor = 'agent:planner'): AuditEvent => ({ ...event(kind, title, payload), event_id: ++id, actor })
  const onTheTrail = (e: AuditEvent) => renderToStaticMarkup(createElement(MemoryRouter, null, createElement(EventRow, { event: e })))
  const onTheRun = (e: AuditEvent, accepted?: ReadonlyMap<number, string>) => renderToStaticMarkup(createElement(Moment, { event: e, accepted }))
  const count = (html: string, phrase: RegExp) => (html.match(phrase) ?? []).length

  const cashFloor = {
    rule_id: 'R3-cash-floor',
    rule_version: '1.0',
    title: 'Enough cash stays in the bank',
    outcome: 'deny',
    message: 'Investing $150,000 would leave $64,000 in cash. The floor is $106,800. The most that can be invested is $107,200.',
    facts: { amount: 150000, cash_after: 64000, cash_floor: 106800 },
    max_allowed: 107200,
  }
  const editRefused = row('edit.denied', 'Edit refused by R3-cash-floor: Investing $150,000 would leave $64,000 in cash.', { rule_id: cashFloor.rule_id, message: cashFloor.message, user_id: 'advisor-1', user_name: 'Maya Okafor', result: cashFloor }, 'system:policy')

  it('says whose edit was refused and by which rule, and says "edit refused" once', () => {
    const title = eventTitle(editRefused)
    expect(title).toBe('Maya Okafor\u2019s edit refused by the cash-floor rule: this would leave $64,000 against a floor of $106,800. Most allowed: $107,200.')
    expect(count(title, /edit refused/gi)).toBe(1)
    // The audit trail labels the row "Edit refused". The title adds the person and the rule and does not repeat the label as a sentence.
    expect(onTheTrail(editRefused)).not.toContain('Edit refused. Refused')
    expect(onTheRun(editRefused)).toContain(title)
  })

  const proposed = row('recommendation.proposed', 'Proposed: Invest $180,000 in MP-BAL', { kind: 'invest_cash', title: 'Invest $180,000 in MP-BAL', amount: 180000, portfolio_id: 'MP-BAL' })
  const refused = row('recommendation.denied', 'Refused by R3-cash-floor: Investing $180,000 would leave $34,000 in cash.', { rule_id: 'R3-cash-floor', message: 'Investing $180,000 would leave $34,000 in cash.', proposal: proposed.payload }, 'system:policy')
  const proposedAgain = row('recommendation.proposed', 'Proposed: Invest $105,000 in MP-BAL', { kind: 'invest_cash', title: 'Invest $105,000 in MP-BAL', amount: 105000, portfolio_id: 'MP-BAL' })
  const acceptedIt = row('recommendation.accepted', 'Accepted: Invest $105,000 in Balanced Growth', { title: 'Invest $105,000 in Balanced Growth', recommendation_id: 'REC-1' }, 'system:policy')
  const proposedOutside = row('recommendation.proposed', 'Proposed: Discuss bringing the money held at outside firms to the bank', { kind: 'consolidate_held_away', title: 'Discuss bringing the money held at outside firms to the bank', amount: 60000, portfolio_id: null })
  const acceptedOutside = row('recommendation.accepted', 'Accepted: Discuss bringing the money held at Larkspur Securities to the bank', { title: 'Discuss bringing the money held at Larkspur Securities to the bank', recommendation_id: 'REC-2' }, 'system:policy')
  const run = [proposed, refused, proposedAgain, acceptedIt, proposedOutside, acceptedOutside]

  it('names a portfolio, never its id, on the audit trail and on the run screen', () => {
    expect(eventTitle(proposed)).toBe('Proposed: Invest $180,000 in Balanced Growth')
    for (const screen of [onTheTrail, onTheRun]) {
      expect(screen(proposed)).toContain('Proposed: Invest $180,000 in Balanced Growth')
      expect(screen(proposed)).not.toContain('MP-BAL')
      expect(screen(acceptedIt)).toContain('Accepted: Invest $105,000 in Balanced Growth')
    }
    // The run screen names the refused proposal in full, from the proposal the refusal carries.
    expect(onTheRun(refused)).toContain('<s>Invest $180,000 in Balanced Growth</s>')
  })

  it('gives a proposal the title it was accepted under, where the list shows both rows', () => {
    const accepted = acceptedTitles(run)
    expect(eventTitle(proposedOutside)).toBe('Proposed: Discuss bringing the money held at outside firms to the bank')
    expect(eventTitle(proposedOutside, accepted)).toBe('Proposed: Discuss bringing the money held at Larkspur Securities to the bank')
    expect(eventTitle(proposedAgain, accepted)).toBe('Proposed: Invest $105,000 in Balanced Growth')
    expect(onTheRun(proposedOutside, accepted)).toContain('held at Larkspur Securities')
    // A refused proposal keeps its own title, and so does a proposal whose verdict is not in the list. Order does not matter.
    expect(eventTitle(proposed, accepted)).toBe('Proposed: Invest $180,000 in Balanced Growth')
    expect(acceptedTitles([proposedOutside]).size).toBe(0)
    expect(acceptedTitles([...run].reverse())).toEqual(accepted)
    // Another run's verdict is never paired with this run's proposal.
    expect(acceptedTitles([proposedOutside, { ...acceptedOutside, run_id: 'RUN-OTHER' }]).size).toBe(0)
  })

  it('marks unchecked model text once, with the tag and not also in the title', () => {
    const finding = row('finding.added', 'Finding the model wrote, not yet checked: Liquid cash is $214,000 across checking and savings.', { text: 'Liquid cash is $214,000 across checking and savings.', unchecked_model_text: true })
    const question = row('question.added', 'Open question the model wrote, not yet checked: Are the goals on record still right?', { text: 'Are the goals on record still right?', unchecked_model_text: true })
    expect(eventTitle(finding)).toBe('Finding the model wrote: Liquid cash is $214,000 across checking and savings.')
    expect(eventTitle(question)).toBe('Open question the model wrote: Are the goals on record still right?')
    for (const screen of [onTheTrail, onTheRun]) for (const e of [finding, question]) expect(count(screen(e), /not yet checked/gi)).toBe(1)
  })

  it('does not say a data request or a plan on hold waits for approval', () => {
    const waiting = (lane: string, status: string) => row('approval.requested', 'Waiting for an advisor to review', { lane, status }, 'system:release')
    expect(eventTitle(waiting('fast', 'ready'))).toBe('Waiting for an advisor to review')
    expect(eventTitle(waiting('full_review', 'ready'))).toBe('Waiting for an advisor to review')
    for (const e of [waiting('data_request', 'needs_data'), waiting('hold', 'held')]) {
      expect(eventTitle(e)).toBe('Kept for the advisor to read. This plan cannot be approved.')
      expect(onTheRun(e)).not.toContain('Paused for a person')
    }
    expect(onTheRun(waiting('fast', 'ready'))).toContain('Paused for a person')
  })

  it('counts every refusal the run screen draws as a refusal', () => {
    const kinds = ['recommendation.denied', 'tool.denied', 'edit.denied', 'approval.denied', 'model.denied']
    for (const kind of kinds) {
      const e = row(kind, 'Refused', { rule_id: 'R3-cash-floor', message: 'Too much.' }, 'system:policy')
      expect(isRefusal(e)).toBe(true)
      expect(onTheRun(e)).toContain('run-refusal')
    }
    for (const kind of ['recommendation.accepted', 'statement.dropped', 'run.failed']) {
      const e = row(kind, 'Something else', {})
      expect(isRefusal(e)).toBe(false)
      expect(onTheRun(e)).not.toContain('run-refusal')
    }
  })
})

describe('text the model wrote before the check step', () => {
  const WRONG = 'The sale of the property added $560,000 to the accounts.'
  const RIGHT = 'Liquid cash is $690,000 across checking and savings.'
  let id = 0
  const row = (kind: string, payload: Record<string, unknown>, title = kind): AuditEvent => ({ ...event(kind, title, payload), event_id: ++id })

  const reading = row('tool.called', { tool: 'banking.get_accounts', arguments: { household_id: 'HH-0042' } }, 'Called banking.get_accounts')
  const addWrong = row('tool.called', { tool: 'plan.add_finding', arguments: { text: WRONG, refs: ['a:b'] }, unchecked_model_text: true }, 'Called plan.add_finding with text the model wrote, not yet checked')
  const wrong = row('finding.added', { text: WRONG, statement_id: 'S-02', unchecked_model_text: true }, `Finding the model wrote, not yet checked: ${WRONG}`)
  const right = row('finding.added', { text: RIGHT, statement_id: 'S-01', unchecked_model_text: true }, `Finding the model wrote, not yet checked: ${RIGHT}`)
  const question = row('question.added', { text: 'Is any of it set aside for tax?', unchecked_model_text: true })
  const propose = row('tool.called', { tool: 'plan.propose_recommendation', arguments: { kind: 'invest_cash', amount: 580000, rationale: [{ text: RIGHT, refs: [] }, { text: WRONG, refs: [] }] }, unchecked_model_text: true })
  const refused = row('tool.denied', { tool: 'place_trade', arguments: { text: WRONG }, unchecked_model_text: true, rule_id: 'R6-tool-scope', message: 'agent:planner may not call place_trade.' })
  const drop = row('statement.dropped', { text: WRONG, statement_id: 'S-02', reason: 'quotes a figure that is not in the cited evidence: $560,000', section: 'finding' }, 'Dropped a statement: quotes a figure that is not in the cited evidence: $560,000')
  const run = [reading, addWrong, right, wrong, question, propose, refused, drop]
  const dropped = droppedSentences(run)
  const labels = (e: AuditEvent, d = dropped) => uncheckedTags(e, d).map((t) => t.label)

  it('tags every row that holds unchecked model text, and no other row', () => {
    expect(run.filter(isUncheckedModelText)).toEqual([addWrong, right, wrong, question, propose, refused])
    expect(labels(reading)).toEqual([])
    expect(labels(drop)).toEqual([])
    expect(labels(right)).toEqual([NOT_YET_CHECKED])
    expect(labels(question)).toEqual([NOT_YET_CHECKED])
    // A row written before this change has no mark. A finding or a question is tagged all the same.
    expect(labels(row('finding.added', { text: RIGHT }, `Finding: ${RIGHT}`))).toEqual([NOT_YET_CHECKED])
  })

  it('says so on a row whose sentence the check later dropped, so it does not read as a fact', () => {
    expect(labels(wrong)).toEqual([NOT_YET_CHECKED, LATER_DROPPED])
    expect(labels(addWrong)).toEqual([NOT_YET_CHECKED, LATER_DROPPED])
    expect(labels(refused)).toEqual([NOT_YET_CHECKED, LATER_DROPPED])
    expect(labels(propose)).toEqual([NOT_YET_CHECKED, PARTLY_DROPPED])
    // Before the drop has arrived on a live run, the row is still tagged as not yet checked.
    expect(labels(wrong, droppedSentences(run.slice(0, -1)))).toEqual([NOT_YET_CHECKED])
    // Spacing does not hide a match: the backend stores a statement on one line.
    expect(labels(row('finding.added', { text: `  ${WRONG.replace(' added ', '  added\n')} ` }))).toEqual([NOT_YET_CHECKED, LATER_DROPPED])
  })

  it('shows the tags on the audit trail and on the run screen', () => {
    const onTheTrail = (e: AuditEvent) => renderToStaticMarkup(createElement(MemoryRouter, null, createElement(EventRow, { event: e, showHousehold: true, dropped })))
    const onTheRun = (e: AuditEvent) => renderToStaticMarkup(createElement(Moment, { event: e, dropped }))
    for (const screen of [onTheTrail, onTheRun]) {
      for (const e of [addWrong, right, wrong, question, propose]) expect(screen(e)).toContain(NOT_YET_CHECKED)
      for (const e of [addWrong, wrong]) expect(screen(e)).toContain(LATER_DROPPED)
      expect(screen(propose)).toContain(PARTLY_DROPPED)
      expect(screen(right)).not.toContain(LATER_DROPPED)
      for (const e of [reading, drop]) expect(screen(e)).not.toContain(NOT_YET_CHECKED)
    }
    expect(onTheTrail(refused)).toContain(NOT_YET_CHECKED)
  })
})
