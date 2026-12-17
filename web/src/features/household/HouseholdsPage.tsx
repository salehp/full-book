import { useState } from 'react'
import { Link } from 'react-router'
import { useHouseholds } from '../../api/hooks'
import { EmptyState, ErrorState, Loading, Tag } from '../../brand'
import { date, plural } from '../../lib/format'
import { usePageTitle } from '../../lib/usePageTitle'

type Filter = 'all' | 'uncovered' | 'covered'

export function HouseholdsPage() {
  usePageTitle('Households')
  const households = useHouseholds()
  const [filter, setFilter] = useState<Filter>('all')
  const all = households.data ?? []
  const shown = all.filter((h) => filter === 'all' || (filter === 'covered') === h.covered)
  const uncovered = all.filter((h) => !h.covered).length
  const tabs: { id: Filter; label: string; n: number }[] = [
    { id: 'all', label: 'The whole book', n: all.length },
    { id: 'uncovered', label: 'No advisor', n: uncovered },
    { id: 'covered', label: 'Has an advisor', n: all.length - uncovered },
  ]

  return (
    <div className="page">
      <header className="page-head">
        <h1>Households</h1>
        <p className="lede">
          The book is every household the bank serves.{households.data ? ` It holds ${plural(all.length, 'household')}, and ${uncovered} have no advisor.` : ''} The agent plans only for households with no advisor. Every household is generated: nobody here is a real person.
        </p>
      </header>
      <div className="fb-tabs" role="group" aria-label="Filter by advisor">
        {tabs.map((t) => (
          <button key={t.id} type="button" className="fb-tab" aria-pressed={filter === t.id} onClick={() => setFilter(t.id)}>
            {t.label}
            <span className="fb-count">{t.n}</span>
          </button>
        ))}
      </div>
      {households.isPending ? (
        <Loading label="Loading households" lines={8} />
      ) : households.error ? (
        <ErrorState error={households.error} what="the households" onRetry={() => void households.refetch()} />
      ) : shown.length === 0 ? (
        <EmptyState title="No households match this filter." />
      ) : (
        <table className="table">
          <thead>
            <tr>
              <th scope="col">Household</th>
              <th scope="col">City</th>
              <th scope="col">Segment</th>
              <th scope="col">Customer since</th>
              <th scope="col">Advisor</th>
            </tr>
          </thead>
          <tbody>
            {shown.map((h) => (
              <tr key={h.household_id}>
                <th scope="row">
                  <Link to={`/households/${h.household_id}`}>{h.name}</Link> <span className="mono muted">{h.household_id}</span>
                </th>
                <td>{h.city}</td>
                <td>{h.segment === 'affluent' ? 'Affluent' : 'Mass affluent'}</td>
                <td>{date(h.relationship_since)}</td>
                <td>{h.covered ? <Tag tone="green">Has an advisor</Tag> : <Tag tone="brass">No advisor</Tag>}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </div>
  )
}
