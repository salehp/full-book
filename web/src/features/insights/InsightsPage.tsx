// The book-level feed: what the insight agent noticed, grouped by kind, each
// with the records behind it.

import { Link } from 'react-router'
import { useInsights } from '../../api/hooks'
import type { Evidence, Insight, InsightKind } from '../../api/types'
import { AgentLabel, Button, ButtonLink, EmptyState, ErrorState, Eyebrow, Loading, Note } from '../../brand'
import { date, money, plural, tidy } from '../../lib/format'
import { insightKindMeaning, insightKindPlural, words } from '../../lib/labels'
import { usePageTitle } from '../../lib/usePageTitle'
import { usePrepare } from '../run/usePrepare'

const ORDER: InsightKind[] = ['money_in_motion', 'maturing_deposit', 'idle_cash', 'life_event', 'upcoming_commitment', 'stale_record']

export function EvidenceList({ evidence }: { evidence: Evidence[] }) {
  return (
    <ul className="ev-list">
      {evidence.map((e) => (
        <li key={e.ref}>
          <span className="ev-list__label">{tidy(e.label)}</span>
          <span className="ev-list__value">{tidy(e.value)}</span>
          <span className="ev-list__meta">
            {words(e.source)} gateway, as of {date(e.as_of)} <span className="mono">{e.ref}</span>
          </span>
        </li>
      ))}
    </ul>
  )
}

function InsightRow({ insight, onPrepare, preparing }: { insight: Insight; onPrepare: () => void; preparing: boolean }) {
  return (
    <li className="insight">
      <div className="insight__main">
        <h3>{tidy(insight.headline)}</h3>
        <p>{tidy(insight.detail)}</p>
        <p className="insight__who">
          <Link to={`/households/${insight.household_id}`}>{insight.household_name}</Link> <span className="mono muted">{insight.household_id}</span>
          <span className="muted"> · priority score {Math.round(insight.score)}</span>
        </p>
        <details>
          <summary>Evidence: {plural(insight.evidence.length, 'record')}</summary>
          <EvidenceList evidence={insight.evidence} />
        </details>
      </div>
      <div className="insight__amount mono">{insight.amount != null ? money(insight.amount) : ''}</div>
      <div className="insight__action">
        {insight.plan_id ? (
          <ButtonLink small to={`/plans/${insight.plan_id}`}>
            Open the plan
          </ButtonLink>
        ) : (
          <Button small onClick={onPrepare} disabled={preparing}>
            {preparing ? 'Starting' : 'Prepare a plan now'}
          </Button>
        )}
      </div>
    </li>
  )
}

export function InsightsPage() {
  usePageTitle('Insights')
  const insights = useInsights()
  const { prepare, pendingFor, error } = usePrepare()
  const all = insights.data ?? []
  const kinds = [...ORDER, ...([...new Set(all.map((i) => i.kind))].filter((k) => !ORDER.includes(k)) as InsightKind[])]
  const households = new Set(all.map((i) => i.household_id)).size

  return (
    <div className="page">
      <header className="page-head">
        <AgentLabel>Insight agent</AgentLabel>
        <h1>What the agent noticed across the book</h1>
        <p className="lede">
          An insight is a reason to plan for a household, with the records behind it.
          {insights.data ? ` The insight agent found ${plural(all.length, 'insight')} across ${plural(households, 'household')} with no advisor.` : ''} It reads and scores. It writes nothing but these cards.
        </p>
      </header>
      {error && (
        <Note tone="refusal" role="alert">
          The run could not be started. {error.message}
        </Note>
      )}
      {insights.isPending ? (
        <Loading label="Loading insights" lines={6} />
      ) : insights.error ? (
        <ErrorState error={insights.error} what="the insights" onRetry={() => void insights.refetch()} />
      ) : all.length === 0 ? (
        <EmptyState title="No insights yet.">
          <p>The insight scan runs with the overnight job. Nothing has been found so far.</p>
        </EmptyState>
      ) : (
        <>
          <nav className="kind-nav" aria-label="Kinds of insight">
            {kinds.map((kind) => {
              const n = all.filter((i) => i.kind === kind).length
              return n === 0 ? null : (
                <a key={kind} href={`#kind-${kind}`}>
                  {insightKindPlural[kind] ?? words(kind)} <span className="mono">{n}</span>
                </a>
              )
            })}
          </nav>
          {kinds.map((kind) => {
            const rows = all.filter((i) => i.kind === kind)
            if (rows.length === 0) return null
            const total = rows.reduce((sum, i) => sum + (i.amount ?? 0), 0)
            return (
              <section key={kind} id={`kind-${kind}`} className="kind" aria-labelledby={`kind-title-${kind}`}>
                <div className="kind__head">
                  <div>
                    <h2 id={`kind-title-${kind}`}>{insightKindPlural[kind] ?? words(kind)}</h2>
                    <p className="muted">{insightKindMeaning[kind] ?? ''}</p>
                  </div>
                  <p className="kind__total">
                    <Eyebrow as="span">{plural(rows.length, 'insight')}</Eyebrow>
                    {total > 0 && (
                      <span className="num">
                        {money(total)}
                        {/* For money in motion the amount is the sum of the transfers seen, not a monthly figure. */}
                        {kind === 'money_in_motion' ? ' sent in total' : ''}
                      </span>
                    )}
                  </p>
                </div>
                <ul className="insights">
                  {rows.map((i) => (
                    <InsightRow key={i.insight_id} insight={i} onPrepare={() => prepare(i.household_id)} preparing={pendingFor === i.household_id} />
                  ))}
                </ul>
              </section>
            )
          })}
        </>
      )}
    </div>
  )
}
