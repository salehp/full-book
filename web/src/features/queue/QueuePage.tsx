// The morning queue. The agent's overnight work is the home screen.

import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useNavigate } from 'react-router'
import { useInsights, useMetrics, useQueue, useStatus } from '../../api/hooks'
import type { Insight, Lane, QueueItem } from '../../api/types'
import { AgentLabel, Button, EmptyState, ErrorState, Eyebrow, Kbd, LaneTag, Loading, StatusTag } from '../../brand'
import { duration, longDate, money, percent, plural, tidy } from '../../lib/format'
import { LANES, insightLabel, laneLabel } from '../../lib/labels'
import { overnightSentence } from '../../lib/queueSentence'
import { usePageTitle } from '../../lib/usePageTitle'
import { ArrowIcon } from '../shell/icons'
import { queueKeyAction, tabbedAfter } from './keys'
import { PrepareDialog } from './PrepareDialog'

type Filter = Lane | 'all'

function typingTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) return false
  return ['INPUT', 'TEXTAREA', 'SELECT'].includes(target.tagName) || target.isContentEditable
}

// A button or a link: something Enter would act on by itself.
const CONTROL = 'a,button,summary,[role="button"]'

/** A different kind and a different household in each card, so the strip shows the range. */
function spread(insights: Insight[], limit: number): Insight[] {
  const kinds = new Set<string>()
  const households = new Set<string>()
  const picked: Insight[] = []
  for (const i of insights) {
    if (kinds.has(i.kind) || households.has(i.household_id)) continue
    kinds.add(i.kind)
    households.add(i.household_id)
    picked.push(i)
  }
  const rest = insights.filter((i) => !picked.includes(i) && !households.has(i.household_id))
  return [...picked, ...rest].slice(0, limit)
}

function Row({ item, selected, reveal, onOpen }: { item: QueueItem; selected: boolean; reveal: boolean; onOpen: () => void }) {
  const ref = useRef<HTMLLIElement>(null)
  // Only the keyboard moves the page. Loading the queue must not scroll it.
  useEffect(() => {
    if (selected && reveal) ref.current?.scrollIntoView({ block: 'nearest' })
  }, [selected, reveal])
  const decided = item.status === 'released' || item.status === 'approved' || item.status === 'rejected'
  return (
    <li
      ref={ref}
      className={`q-row${selected ? ' is-selected' : ''}`}
      aria-current={selected ? 'true' : undefined}
      onClick={(e) => {
        if (!(e.target instanceof HTMLElement && e.target.closest('a,button'))) onOpen()
      }}
    >
      <div className="q-score" title="Priority score from the scorecard, out of 100">
        <span className="num">{Math.round(item.score)}</span>
        <span className="sr-only"> out of 100, priority score</span>
      </div>
      <div className="q-who">
        <Link to={`/plans/${item.plan_id}`} className="q-name">
          {item.household_name}
        </Link>
        <p className="q-meta">
          {item.city} <span className="mono">{item.household_id}</span>
        </p>
      </div>
      <div className="q-body">
        <p className="q-why">
          <span className="q-kinds">{item.insight_kinds.map(insightLabel).join(' · ') || 'On request'}</span>
          {tidy(item.why)}
        </p>
        <p className="q-rec">{tidy(item.headline)}</p>
        {(item.denials > 0 || item.open_questions > 0) && (
          <p className="q-signals">
            {item.denials > 0 && <span className="q-signal q-signal--refusal">{plural(item.denials, 'refusal')} re-planned</span>}
            {item.open_questions > 0 && <span className="q-signal q-signal--question">{plural(item.open_questions, 'open question')}</span>}
          </p>
        )}
      </div>
      <div className="q-amount mono">{item.amount != null ? money(item.amount) : <span className="muted">no amount</span>}</div>
      <div className="q-lane">
        <LaneTag lane={item.lane} />
        {decided && <StatusTag status={item.status} />}
      </div>
      <span className="q-go" aria-hidden="true">
        <ArrowIcon />
      </span>
    </li>
  )
}

export function QueuePage() {
  usePageTitle('Morning queue')
  const navigate = useNavigate()
  const status = useStatus()
  const metrics = useMetrics()
  const queue = useQueue()
  const insights = useInsights()
  const [filter, setFilter] = useState<Filter>('all')
  const [cursor, setCursor] = useState(0)
  const [preparing, setPreparing] = useState(false)
  const [byKeyboard, setByKeyboard] = useState(false)

  const items = useMemo(() => queue.data ?? [], [queue.data])
  const shown = useMemo(() => (filter === 'all' ? items : items.filter((i) => i.lane === filter)), [items, filter])
  const index = Math.min(cursor, Math.max(0, shown.length - 1))

  // J, K and Enter. The rule is written down in keys.ts: Enter opens the
  // selected plan unless the reader tabbed to a button or a link.
  const tabbed = useRef(false)
  useEffect(() => {
    const onPointer = () => {
      tabbed.current = tabbedAfter(tabbed.current, { pointer: true })
    }
    const onKey = (e: KeyboardEvent) => {
      const target = e.target instanceof HTMLElement ? e.target : null
      const onControl = target?.closest(CONTROL) != null
      const action = queueKeyAction(
        { key: e.key, modified: e.metaKey || e.ctrlKey || e.altKey },
        {
          typing: typingTarget(e.target),
          elsewhere: document.querySelector('dialog[open]') != null || target?.closest('#ask-panel') != null,
          onControl,
          tabbed: tabbed.current,
        },
      )
      if (action === 'down' || action === 'up') {
        // The keyboard is on the queue now, so focus leaves the link or tab that a click left it on.
        tabbed.current = tabbedAfter(tabbed.current, { key: e.key })
        if (onControl && document.activeElement instanceof HTMLElement) document.activeElement.blur()
        setByKeyboard(true)
        setCursor(action === 'down' ? Math.min(index + 1, shown.length - 1) : Math.max(index - 1, 0))
      } else if (action === 'open' && shown[index]) {
        // Enter must not also press the button or follow the link that holds the focus.
        e.preventDefault()
        navigate(`/plans/${shown[index].plan_id}`)
      } else if (e.key === 'Tab') {
        tabbed.current = tabbedAfter(tabbed.current, { key: e.key })
      }
    }
    window.addEventListener('keydown', onKey)
    window.addEventListener('pointerdown', onPointer, true)
    return () => {
      window.removeEventListener('keydown', onKey)
      window.removeEventListener('pointerdown', onPointer, true)
    }
  }, [index, shown, navigate])

  const firstName = status.data?.user.name.split(' ')[0]
  const m = metrics.data
  const strip = spread(insights.data ?? [], 4)

  return (
    <div className="page page--queue">
      <header className="q-head">
        <div>
          <Eyebrow>{status.data ? longDate(status.data.as_of_date) : 'Morning queue'}</Eyebrow>
          <h1 className="q-greeting">{firstName ? `Good morning, ${firstName}.` : 'Good morning.'}</h1>
          {m && queue.data ? (
            <p className="q-sentence">{overnightSentence(m, queue.data)}</p>
          ) : metrics.error || queue.error ? (
            <p className="q-sentence muted">The overnight plans could not be loaded.</p>
          ) : (
            <p className="q-sentence muted">Loading the overnight plans.</p>
          )}
          <p className="q-intro">
            Each plan is for a household with no advisor. Open one to check the evidence behind each line, edit it, and approve or reject it. Nothing here reaches a customer.
            {status.data?.model.scripted && ' The scripted model wrote these plans. It follows fixed steps in place of a language model, with the same tools and the same policy rules.'}
          </p>
        </div>
        <div className="q-head__action">
          <Button variant="primary" onClick={() => setPreparing(true)}>
            Prepare a plan now
          </Button>
          <p>Watch the agent work on one household.</p>
        </div>
      </header>

      {m && (
        <dl className="figures" aria-label="The book this morning">
          <div>
            <dt>No advisor</dt>
            <dd>
              <span className="num">{m.households_uncovered}</span> <small>of {m.households_in_book} households in the book</small>
            </dd>
          </div>
          <div>
            <dt>Awaiting review</dt>
            <dd>
              <span className="num">{m.awaiting_review}</span> <small>{m.approved > 0 ? `${m.approved} approved` : 'none approved yet'}</small>
            </dd>
          </div>
          <div>
            <dt>Policy refusals</dt>
            <dd>
              <span className="num">{m.policy_denials}</span> <small>each shown on its plan</small>
            </dd>
          </div>
          <div>
            <dt>Statements dropped</dt>
            <dd>
              <span className="num">{m.statements_dropped}</span> <small>by the evidence check</small>
            </dd>
          </div>
          <div>
            <dt>Median review time</dt>
            <dd>
              {m.median_review_seconds != null ? <span className="num">{duration(m.median_review_seconds * 1000)}</span> : <span className="figures__none">No reviews yet</span>}{' '}
              {m.edit_rate != null && <small>{percent(m.edit_rate)} edited</small>}
            </dd>
          </div>
        </dl>
      )}

      {strip.length > 0 && (
        <section className="strip" aria-labelledby="strip-title">
          <div className="section-head">
            <AgentLabel>Noticed across the book</AgentLabel>
            <h2 id="strip-title" className="sr-only">
              Insights across the book
            </h2>
            <Link to="/insights">All {insights.data?.length} insights</Link>
          </div>
          <ul className="strip__cards">
            {strip.map((i) => (
              <li key={i.insight_id}>
                <Eyebrow>{insightLabel(i.kind)}</Eyebrow>
                <p className="strip__headline">{tidy(i.headline)}</p>
                <p className="strip__who">
                  <Link to={i.plan_id ? `/plans/${i.plan_id}` : `/households/${i.household_id}`}>{i.household_name}</Link>
                </p>
              </li>
            ))}
          </ul>
        </section>
      )}

      <section aria-labelledby="queue-title">
        <div className="section-head section-head--tabs">
          <h2 id="queue-title">The queue</h2>
          <p className="q-keys">
            <Kbd>J</Kbd> <Kbd>K</Kbd> to move, <Kbd>Enter</Kbd> to open
          </p>
        </div>
        <div className="fb-tabs" role="group" aria-label="Filter by lane">
          {(['all', ...LANES] as Filter[]).map((f) => {
            const n = f === 'all' ? items.length : items.filter((i) => i.lane === f).length
            return (
              <button
                key={f}
                type="button"
                className="fb-tab"
                aria-pressed={filter === f}
                onClick={() => {
                  setFilter(f)
                  setCursor(0)
                }}
              >
                {f === 'all' ? 'All plans' : laneLabel[f]}
                <span className="fb-count">{n}</span>
              </button>
            )
          })}
        </div>

        {queue.isPending ? (
          <Loading label="Loading the queue" lines={6} />
        ) : queue.error ? (
          <ErrorState error={queue.error} what="the queue" onRetry={() => void queue.refetch()} />
        ) : items.length === 0 ? (
          <EmptyState title="No plans are waiting.">
            <p>The overnight job has not prepared anything yet. You can run one household now.</p>
            <Button variant="primary" onClick={() => setPreparing(true)}>
              Prepare a plan now
            </Button>
          </EmptyState>
        ) : shown.length === 0 ? (
          <EmptyState title="No plans in this lane.">
            <Button onClick={() => setFilter('all')}>Show all plans</Button>
          </EmptyState>
        ) : (
          <>
            <div className="q-cols" aria-hidden="true">
              <span>Score</span>
              <span>Household</span>
              <span>Why it is here, and what the agent recommends</span>
              <span className="q-cols__amount">Amount</span>
              <span>Lane</span>
            </div>
            <ol className="q-list">
              {shown.map((item, i) => (
                <Row key={item.plan_id} item={item} selected={i === index} reveal={byKeyboard} onOpen={() => navigate(`/plans/${item.plan_id}`)} />
              ))}
            </ol>
          </>
        )}
      </section>

      <PrepareDialog open={preparing} onClose={() => setPreparing(false)} />
    </div>
  )
}
