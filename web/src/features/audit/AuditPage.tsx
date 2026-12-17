// The global audit trail, newest first. The filters run on the server over the
// whole trail, so an approval is found however much was clicked after it.

import { useMemo } from 'react'
import { useSearchParams } from 'react-router'
import { MOCK } from '../../api/client'
import { useAudit, useAuditFilters } from '../../api/hooks'
import { Button, EmptyState, ErrorState, Loading, Note } from '../../brand'
import { droppedSentences } from '../../lib/events'
import { date } from '../../lib/format'
import { actorLabel, eventKindLabel } from '../../lib/labels'
import { usePageTitle } from '../../lib/usePageTitle'
import { EventRow } from './EventRow'
import { NO_FILTERS, aboutIsUnfinished, auditQuery, choices, countSentence, isFiltered, readFilters, writeFilters, type AuditFilterState } from './filters'

// Every statement the evidence check dropped, whatever the filters say.
const EVERY_DROP = { kind: 'statement.dropped', limit: 2000 }

export function AuditPage() {
  usePageTitle('Audit trail')
  const [params, setParams] = useSearchParams()
  const filters = useMemo(() => readFilters(params), [params])
  const set = (change: Partial<AuditFilterState>) => setParams(writeFilters({ ...filters, ...change }), { replace: true })

  const unfinished = aboutIsUnfinished(filters.about)
  const audit = useAudit(auditQuery(filters), !unfinished)
  const lists = useAuditFilters()
  const drops = useAudit(EVERY_DROP)
  const events = useMemo(() => audit.data ?? [], [audit.data])
  // Worked out over the whole trail, not the rows on screen, so a filter cannot hide that a sentence was dropped.
  const dropped = useMemo(() => droppedSentences(drops.data ?? []), [drops.data])
  const days = [...new Set(events.map((e) => date(e.ts)))]
  const filtered = isFiltered(filters)

  return (
    <div className="page">
      <header className="page-head">
        <h1>Audit trail</h1>
        <p className="lede">Every step the agents, the policy code and the advisors take is written here as it happens.</p>
      </header>
      <Note>
        <strong>The audit trail cannot be edited.</strong> Rows can only be added: the application’s database role has no permission to update or delete a row.
        {MOCK && ' In mock mode there is no database. These events are kept in the browser and start again when the page reloads.'}
      </Note>

      <div className="filters" style={{ gridTemplateColumns: '200px 240px 200px minmax(0, 1fr)' }}>
        <label className="fb-field">
          <span>Who</span>
          <select className="fb-select" value={filters.actor} onChange={(e) => set({ actor: e.target.value })}>
            <option value="">Everyone</option>
            {choices(lists.data?.actors, filters.actor).map((a) => (
              <option key={a} value={a}>
                {actorLabel(a)}
              </option>
            ))}
          </select>
        </label>
        <label className="fb-field">
          <span>What</span>
          <select className="fb-select" value={filters.kind} onChange={(e) => set({ kind: e.target.value })}>
            <option value="">Every kind of event</option>
            {choices(lists.data?.kinds, filters.kind).map((k) => (
              <option key={k} value={k}>
                {eventKindLabel(k)}
              </option>
            ))}
          </select>
        </label>
        <label className="fb-field">
          <span>Household or plan</span>
          <input className="fb-input mono" value={filters.about} onChange={(e) => set({ about: e.target.value })} placeholder="HH-0007 or PLAN-0007-1" spellCheck={false} aria-invalid={unfinished} />
        </label>
        <p className="filters__count" role="status">
          {unfinished ? 'Type a household such as HH-0007, or a plan such as PLAN-0007-1.' : countSentence(audit.data, filters)}
        </p>
      </div>
      <p className="muted">
        <label>
          <input type="checkbox" checked={filters.screenReads} onChange={(e) => set({ screenReads: e.target.checked })} /> Include screen reads.
        </label>{' '}
        A screen read is a row for the data a screen loads when a person opens it. Decisions, edits and everything the agents did are always shown.
      </p>

      {unfinished ? (
        <EmptyState title="Finish the household or plan to filter by it." />
      ) : audit.isPending ? (
        <Loading label="Loading the audit trail" lines={8} />
      ) : audit.error ? (
        <ErrorState error={audit.error} what="the audit trail" onRetry={() => void audit.refetch()} />
      ) : events.length === 0 && !filtered ? (
        <EmptyState title="Nothing has been recorded yet.">
          <p>Events appear here as soon as an agent or an advisor does something.</p>
        </EmptyState>
      ) : events.length === 0 ? (
        <EmptyState title="No events match these filters.">
          <p>The filters were run over the whole audit trail.{filters.screenReads ? '' : ' Screen reads are left out.'}</p>
          <Button onClick={() => setParams(writeFilters({ ...NO_FILTERS, screenReads: filters.screenReads }), { replace: true })}>Clear the filters</Button>
        </EmptyState>
      ) : (
        days.map((day) => (
          <section key={day} className="audit-day" aria-label={day}>
            <h2>{day}</h2>
            <ol className="events">
              {events
                .filter((e) => date(e.ts) === day)
                .map((e) => (
                  <EventRow key={e.event_id} event={e} showHousehold dropped={dropped} />
                ))}
            </ol>
          </section>
        ))
      )}
    </div>
  )
}
