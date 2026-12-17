import { describe, expect, it } from 'vitest'
import type { Lane, PlanStatus, QueueItem } from '../api/types'
import { countQueue, overnightSentence } from './queueSentence'

const item = (lane: Lane, status: PlanStatus = lane === 'data_request' ? 'needs_data' : lane === 'hold' ? 'held' : 'ready', live_run = false) =>
  ({ lane, status, live_run }) as QueueItem

const many = (n: number, lane: Lane, status?: PlanStatus) => Array.from({ length: n }, () => item(lane, status))

/** The numbers the lane tabs show: every row of a lane, whatever its status. */
const tabs = (queue: QueueItem[]) => (['fast', 'full_review', 'data_request', 'hold'] as Lane[]).map((lane) => queue.filter((i) => i.lane === lane).length)

describe('the overnight sentence', () => {
  it('splits the plans by lane, in the order of the lane tabs', () => {
    const queue = [...many(7, 'fast'), ...many(3, 'full_review'), item('data_request'), item('hold')]
    expect(overnightSentence({ plans_prepared: 12 }, queue)).toBe(
      'Overnight the agent prepared 12 plans. 7 are in the fast lane, 3 are in full review, 1 needs data, 1 is on hold.',
    )
  })

  it('agrees in number', () => {
    const queue = [item('fast'), ...many(2, 'data_request'), ...many(2, 'hold'), ...many(2, 'full_review')]
    expect(overnightSentence({ plans_prepared: 7 }, queue)).toBe(
      'Overnight the agent prepared 7 plans. 1 is in the fast lane, 2 are in full review, 2 need data, 2 are on hold.',
    )
  })

  it('leaves out lanes with nothing in them', () => {
    expect(overnightSentence({ plans_prepared: 1 }, [item('fast')])).toBe('Overnight the agent prepared 1 plan. 1 is in the fast lane.')
  })

  it('keeps a decided plan in its lane, as its lane tab does, and counts decisions apart', () => {
    const queue = [...many(6, 'fast'), item('fast', 'released'), ...many(2, 'full_review'), item('full_review', 'rejected'), item('data_request'), item('hold')]
    expect(overnightSentence({ plans_prepared: 12 }, queue)).toBe(
      'Overnight the agent prepared 12 plans. 7 are in the fast lane, 3 are in full review, 1 needs data, 1 is on hold. So far 1 is approved and 1 was rejected.',
    )
    // The sentence, the tabs and the "approved" tile count the same rows.
    const c = countQueue(queue)
    expect([c.ready, c.fullReview, c.needsData, c.held]).toEqual(tabs(queue))
    expect(c.approved).toBe(queue.filter((i) => i.status === 'released' || i.status === 'approved').length)
    expect(c.prepared).toBe(queue.length)
  })

  it('counts from the rows of the queue, not from a second number', () => {
    // A total from somewhere else could disagree with the list. The rows cannot.
    expect(overnightSentence({ plans_prepared: 99 }, many(2, 'fast'))).toBe('Overnight the agent prepared 2 plans. 2 are in the fast lane.')
    expect(overnightSentence(undefined, many(2, 'fast', 'approved'))).toBe('Overnight the agent prepared 2 plans. 2 are in the fast lane. So far 2 are approved.')
  })

  it('does not say "overnight" for a plan made by a live run', () => {
    const overnight = [...many(7, 'fast'), ...many(3, 'full_review'), item('data_request'), item('hold')]
    const one = [...overnight, item('data_request', 'needs_data', true)]
    expect(overnightSentence({ plans_prepared: 13 }, one)).toBe(
      'The agent has prepared 13 plans: 12 overnight and 1 in a live run. 7 are in the fast lane, 3 are in full review, 2 need data, 1 is on hold.',
    )
    const two = [...one, item('fast', 'ready', true)]
    expect(overnightSentence({ plans_prepared: 14 }, two)).toMatch(/^The agent has prepared 14 plans: 12 overnight and 2 in live runs\. 8 are in the fast lane/)
    expect(overnightSentence({ plans_prepared: 1 }, [item('fast', 'ready', true)])).toBe('The agent has prepared 1 plan in a live run. 1 is in the fast lane.')
    expect(overnightSentence({ plans_prepared: 2 }, [item('fast', 'ready', true), item('hold', 'held', true)])).toBe(
      'The agent has prepared 2 plans in live runs. 1 is in the fast lane, 1 is on hold.',
    )
  })

  it('does not count a plan that is still being drafted, or a run that failed, as prepared', () => {
    const queue = [...many(2, 'fast'), item('fast', 'drafting', true), item('fast', 'failed', true)]
    expect(overnightSentence({ plans_prepared: 2 }, queue)).toBe('Overnight the agent prepared 2 plans. 2 are in the fast lane. 1 more is being prepared. 1 run failed.')
  })

  it('has a plain sentence for an empty night', () => {
    expect(overnightSentence({ plans_prepared: 0 }, [])).toBe('The agent prepared no plans overnight.')
  })
})
