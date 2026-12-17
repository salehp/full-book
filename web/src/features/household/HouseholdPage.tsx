// One household: who they are, what they hold, how money moves, why the
// scorecard ranked them, and what the agent noticed.

import { Link, useParams } from 'react-router'
import { useHousehold, useStatus } from '../../api/hooks'
import type { HouseholdView } from '../../api/types'
import { AgentLabel, Button, ButtonLink, ErrorState, Eyebrow, Loading, Note, Tag } from '../../brand'
import { date, daysBetween, money, percent, plural, tidy } from '../../lib/format'
import { accountKindLabel, insightLabel, riskLabel, words } from '../../lib/labels'
import { usePageTitle } from '../../lib/usePageTitle'
import { useAsk, useAskScope } from '../ask/AskContext'
import { EvidenceList } from '../insights/InsightsPage'
import { usePrepare } from '../run/usePrepare'
import { HouseholdPlans } from './Plans'

const flowKind = { brokerage: 'Brokerage', retirement_provider: 'Retirement provider', robo_adviser: 'Automated investing service' }

function View({ view }: { view: HouseholdView }) {
  const { profile, accounts, cash_flow: flow, score, insights } = view
  usePageTitle(profile.name)
  useAskScope(profile.household_id, view.plan_id, profile.name)
  const ask = useAsk()
  const status = useStatus()
  const { prepare, pendingFor, error } = usePrepare()
  const asOf = status.data?.as_of_date
  const recordAge = asOf ? daysBetween(profile.kyc_reviewed_on, asOf) : null
  const stale = recordAge != null && recordAge > 365
  const maxContribution = Math.max(1, ...score.reason_codes.map((r) => Math.abs(r.contribution)))

  return (
    <div className="page">
      <p className="crumbs">
        <Link to="/households">Households</Link> <span aria-hidden="true">/</span> <span className="mono">{profile.household_id}</span>
      </p>
      <header className="page-head page-head--split">
        <div>
          <Eyebrow>
            {profile.city} · {profile.segment === 'affluent' ? 'Affluent' : 'Mass affluent'} · customer since {date(profile.relationship_since)}
          </Eyebrow>
          <h1>{profile.name}</h1>
          <p className="plan__tags">
            {profile.covered ? <Tag tone="green">Has an advisor</Tag> : <Tag tone="brass">No advisor</Tag>}
            {stale && <Tag tone="slate">Customer record out of date</Tag>}
            {profile.consent.marketing_opt_out && <Tag>Opted out of contact</Tag>}
            {profile.vulnerable_flag && <Tag tone="rust">Vulnerable customer</Tag>}
          </p>
        </div>
        <div className="page-head__actions">
          {view.plan_id ? (
            <ButtonLink to={`/plans/${view.plan_id}`} variant="primary">
              Open the plan
            </ButtonLink>
          ) : profile.covered ? null : (
            <Button variant="primary" disabled={pendingFor != null} onClick={() => prepare(profile.household_id)}>
              {pendingFor ? 'Starting' : 'Prepare a plan now'}
            </Button>
          )}
          <Button onClick={() => ask.setOpen(true)}>Ask about this household</Button>
        </div>
      </header>
      {error && (
        <Note tone="refusal" role="alert">
          The run could not be started. {error.message}
        </Note>
      )}
      {profile.covered && !view.plan_id && <Note>This household already has an advisor, so the overnight job does not plan for it. You can still ask the agent about it.</Note>}

      <div className="hh">
        <div className="hh__main">
          <HouseholdPlans plans={view.plans} current={view.plan_id} />
          <section aria-labelledby="hh-accounts">
            <h2 id="hh-accounts">Accounts</h2>
            <table className="table">
              <thead>
                <tr>
                  <th scope="col">Account</th>
                  <th scope="col">Kind</th>
                  <th scope="col">Rate</th>
                  <th scope="col">Matures</th>
                  <th scope="col" className="amount">
                    Balance
                  </th>
                </tr>
              </thead>
              <tbody>
                {accounts.accounts.map((a) => (
                  <tr key={a.account_id}>
                    <th scope="row">
                      {a.name} <span className="mono muted">{a.account_id}</span>
                    </th>
                    <td>{accountKindLabel[a.kind] ?? words(a.kind)}</td>
                    <td className="mono">{a.interest_rate != null ? percent(a.interest_rate, 2) : ''}</td>
                    <td>{a.maturity_date ? date(a.maturity_date) : ''}</td>
                    <td className="mono amount">{a.kind === 'mortgage' || a.kind === 'credit_card' ? `${money(a.balance)} owed` : money(a.balance)}</td>
                  </tr>
                ))}
              </tbody>
            </table>
            <dl className="totals">
              <div>
                <dt>Liquid cash</dt>
                <dd className="num">{money(accounts.total_liquid_cash)}</dd>
              </div>
              <div>
                <dt>All deposits</dt>
                <dd className="num">{money(accounts.total_deposits)}</dd>
              </div>
              <div>
                <dt>Investments here</dt>
                <dd className="num">{money(accounts.total_investments_at_bank)}</dd>
              </div>
              <div>
                <dt>Liabilities</dt>
                <dd className="num">{money(accounts.total_liabilities)}</dd>
              </div>
            </dl>
          </section>

          <section aria-labelledby="hh-flow">
            <h2 id="hh-flow">Cash flow, last {flow.months} months</h2>
            <dl className="totals">
              <div>
                <dt>Income a month</dt>
                <dd className="num">{money(flow.monthly_income_avg)}</dd>
              </div>
              <div>
                <dt>Spending a month</dt>
                <dd className="num">{money(flow.monthly_spending_avg)}</dd>
              </div>
              <div>
                <dt>Surplus a month</dt>
                <dd className="num">{money(flow.monthly_surplus_avg)}</dd>
              </div>
              <div>
                <dt>Held elsewhere, estimate</dt>
                <dd className="num">{money(flow.estimated_held_away)}</dd>
              </div>
            </dl>
            {flow.external_investment_flows.length > 0 ? (
              <table className="table">
                <caption>Regular transfers to investment firms that are not this bank</caption>
                <thead>
                  <tr>
                    <th scope="col">Firm</th>
                    <th scope="col">Kind</th>
                    <th scope="col">Seen</th>
                    <th scope="col" className="amount">
                      A month
                    </th>
                    <th scope="col" className="amount">
                      Total
                    </th>
                  </tr>
                </thead>
                <tbody>
                  {flow.external_investment_flows.map((f) => (
                    <tr key={f.counterparty}>
                      <th scope="row">{f.counterparty}</th>
                      <td>{flowKind[f.kind] ?? words(f.kind)}</td>
                      <td>
                        {plural(f.months_observed, 'month')}, {date(f.first_seen)} to {date(f.last_seen)}
                      </td>
                      <td className="mono amount">{money(f.monthly_average)}</td>
                      <td className="mono amount">{money(f.total)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            ) : (
              <p className="muted">No regular transfers to outside investment firms.</p>
            )}
            {flow.large_one_offs.length > 0 && (
              <table className="table">
                <caption>Large one-off movements</caption>
                <tbody>
                  {flow.large_one_offs.map((o) => (
                    <tr key={o.transaction_id}>
                      <th scope="row">
                        {o.description} <span className="mono muted">{o.transaction_id}</span>
                      </th>
                      <td>{date(o.date)}</td>
                      <td className="mono amount">{money(o.amount)}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            )}
          </section>

          <section aria-labelledby="hh-insights">
            <div className="section-head">
              <h2 id="hh-insights">What the agent noticed</h2>
              <AgentLabel>{plural(insights.length, 'insight')}</AgentLabel>
            </div>
            {insights.length === 0 ? (
              <p className="muted">Nothing notable. The insight scan found no reason to plan for this household.</p>
            ) : (
              <ul className="insights">
                {insights.map((i) => (
                  <li key={i.insight_id} className="insight insight--plain">
                    <div className="insight__main">
                      <Eyebrow>{insightLabel(i.kind)}</Eyebrow>
                      <h3>{tidy(i.headline)}</h3>
                      <p>{tidy(i.detail)}</p>
                      <details>
                        <summary>Evidence: {plural(i.evidence.length, 'record')}</summary>
                        <EvidenceList evidence={i.evidence} />
                      </details>
                    </div>
                  </li>
                ))}
              </ul>
            )}
          </section>
        </div>

        <aside className="hh__side">
          <section aria-labelledby="hh-score">
            <h2 id="hh-score">Priority score</h2>
            <p className="score">
              <span className="num">{Math.round(score.score)}</span> <small>of 100 · {words(score.band)}</small>
            </p>
            <ul className="reasons">
              {score.reason_codes.map((r) => (
                <li key={r.code}>
                  <span>{r.label}</span>
                  <span className="mono">
                    {r.contribution >= 0 ? '+' : '−'}
                    {Math.abs(r.contribution)}
                  </span>
                  <span className="reasons__bar" aria-hidden="true">
                    <span style={{ width: `${(Math.abs(r.contribution) / maxContribution) * 100}%` }} />
                  </span>
                </li>
              ))}
            </ul>
            {score.reason_codes.length === 0 && <p className="muted">Nothing added to the score.</p>}
            <p className="muted hh__small">
              A transparent scorecard, <span className="mono">{score.model_version}</span>. It stands in for a deployed predictive model.
            </p>
          </section>

          <section aria-labelledby="hh-profile">
            <h2 id="hh-profile">Profile</h2>
            <dl className="facts">
              <div>
                <dt>People</dt>
                <dd>
                  {profile.members.map((m) => (
                    <span key={m.name}>
                      {m.name}, {m.age}
                      {m.occupation ? `, ${m.occupation.toLowerCase()}` : m.role === 'dependent' ? ', dependent' : ''}
                    </span>
                  ))}
                </dd>
              </div>
              <div>
                <dt>Risk tolerance</dt>
                <dd>{riskLabel[profile.risk_tolerance]}</dd>
              </div>
              <div>
                <dt>Customer record reviewed</dt>
                <dd>
                  {date(profile.kyc_reviewed_on)}
                  {recordAge != null && <span className={stale ? 'hh__stale' : 'muted'}> {recordAge} days ago{stale ? ', over the 365-day limit' : ''}</span>}
                </dd>
              </div>
              <div>
                <dt>Marketing contact</dt>
                <dd>{profile.consent.marketing_opt_out ? 'Opted out' : 'Allowed'}</dd>
              </div>
              <div>
                <dt>Last contact</dt>
                <dd>{profile.last_contact_on ? date(profile.last_contact_on) : 'None on file'}</dd>
              </div>
              <div>
                <dt>Goals</dt>
                <dd>
                  {profile.goals.map((g) => (
                    <span key={g.goal_id}>
                      {g.label}: {money(g.target_amount)} by {date(g.target_date)}
                    </span>
                  ))}
                  {profile.goals.length === 0 && 'None on file'}
                </dd>
              </div>
              <div>
                <dt>Commitments</dt>
                <dd>
                  {profile.commitments.map((c) => (
                    <span key={c.commitment_id}>
                      {c.label}: {money(c.amount)} due {date(c.due_date)}
                    </span>
                  ))}
                  {profile.commitments.length === 0 && 'None on file'}
                </dd>
              </div>
            </dl>
          </section>
        </aside>
      </div>
    </div>
  )
}

export function HouseholdPage() {
  const { householdId = '' } = useParams()
  const household = useHousehold(householdId)
  if (household.isPending) {
    return (
      <div className="page">
        <Loading label="Loading the household" lines={7} />
      </div>
    )
  }
  if (household.error) {
    return (
      <div className="page">
        <ErrorState error={household.error} what="this household" onRetry={() => void household.refetch()} />
        <ButtonLink to="/households">All households</ButtonLink>
      </div>
    )
  }
  return <View view={household.data} />
}
