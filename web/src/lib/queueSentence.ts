// The one sentence at the top of the morning queue.
//
// It is counted from the rows of the queue, the same rows the lane tabs and
// the tiles count. A plan stays in its lane after a decision, as it stays under
// its lane tab, so the lane counts here always equal the numbers on the tabs.
// Decisions are counted apart, and equal the "approved" figure on the tiles.

import type { Metrics, QueueItem } from '../api/types'
import { count } from './format'

export interface QueueCounts {
  /** Prepared plans in the fast lane, whatever was decided on them. */
  ready: number
  fullReview: number
  needsData: number
  held: number
  /** Decisions, counted over the same prepared plans. */
  approved: number
  rejected: number
  /** Rows that are not a prepared plan yet: still being drafted, or the run failed. */
  drafting: number
  failed: number
  /** Prepared plans whose run a person started. The overnight job prepared the rest. */
  live: number
  /** Every prepared plan: the four lanes added up. */
  prepared: number
}

export function countQueue(queue: QueueItem[]): QueueCounts {
  const c: QueueCounts = { ready: 0, fullReview: 0, needsData: 0, held: 0, approved: 0, rejected: 0, drafting: 0, failed: 0, live: 0, prepared: 0 }
  for (const item of queue) {
    if (item.status === 'drafting') {
      c.drafting += 1
      continue
    }
    if (item.status === 'failed') {
      c.failed += 1
      continue
    }
    c.prepared += 1
    if (item.live_run) c.live += 1
    if (item.lane === 'data_request') c.needsData += 1
    else if (item.lane === 'hold') c.held += 1
    else if (item.lane === 'full_review') c.fullReview += 1
    else c.ready += 1
    if (item.status === 'approved' || item.status === 'released') c.approved += 1
    else if (item.status === 'rejected') c.rejected += 1
  }
  return c
}

const is = (n: number) => (n === 1 ? 'is' : 'are')
const plans = (n: number) => `${count(n)} ${n === 1 ? 'plan' : 'plans'}`

/** Who prepared the plans. "Overnight" is said only when the overnight job prepared every one. */
function lead(c: QueueCounts): string {
  if (c.live === 0) return `Overnight the agent prepared ${plans(c.prepared)}.`
  const live = `${c.live === c.prepared ? '' : `${c.live} `}in ${c.live === 1 ? 'a live run' : 'live runs'}`
  if (c.live === c.prepared) return `The agent has prepared ${plans(c.prepared)} ${live}.`
  return `The agent has prepared ${plans(c.prepared)}: ${c.prepared - c.live} overnight and ${live}.`
}

/**
 * `metrics` is not counted from: every number comes from the queue's own rows,
 * so the sentence cannot disagree with the list under it.
 */
export function overnightSentence(_metrics: Pick<Metrics, 'plans_prepared'> | undefined, queue: QueueItem[]): string {
  const c = countQueue(queue)
  const unfinished: string[] = []
  if (c.drafting) unfinished.push(`${c.drafting} more ${is(c.drafting)} being prepared.`)
  if (c.failed) unfinished.push(`${c.failed} ${c.failed === 1 ? 'run' : 'runs'} failed.`)
  if (c.prepared === 0) return ['The agent prepared no plans overnight.', ...unfinished].join(' ')

  // The same words and the same order as the lane tabs under the sentence.
  const lanes: string[] = []
  if (c.ready) lanes.push(`${c.ready} ${is(c.ready)} in the fast lane`)
  if (c.fullReview) lanes.push(`${c.fullReview} ${is(c.fullReview)} in full review`)
  if (c.needsData) lanes.push(`${c.needsData} ${c.needsData === 1 ? 'needs' : 'need'} data`)
  if (c.held) lanes.push(`${c.held} ${is(c.held)} on hold`)
  const decisions: string[] = []
  if (c.approved) decisions.push(`${c.approved} ${is(c.approved)} approved`)
  if (c.rejected) decisions.push(`${c.rejected} ${c.rejected === 1 ? 'was' : 'were'} rejected`)

  const sentences = [lead(c), `${lanes.join(', ')}.`]
  if (decisions.length) sentences.push(`So far ${decisions.join(' and ')}.`)
  return [...sentences, ...unfinished].join(' ')
}
