// Every plan prepared for one household, newest first. A second run makes a
// new plan and the queue shows only the newest, so this list is where an
// earlier plan, with its approval and its released drafts, stays reachable.

import { Link } from 'react-router'
import type { PlanSummary } from '../../api/types'
import { LaneTag, StatusTag, Tag } from '../../brand'
import { dateTime, tidy } from '../../lib/format'

/** The plans to list: all of them once there is more than the one the queue shows. */
export function plansToList(plans: PlanSummary[], current: string | null): PlanSummary[] {
  return plans.some((p) => p.plan_id !== current) ? plans : []
}

const DECIDED = new Set<PlanSummary['status']>(['approved', 'released', 'rejected'])

/** "on 16 Dec 2026, 21:25", to follow the status tag of a decided plan. Nothing for a plan with no decision. */
export function decisionLine(plan: PlanSummary): string {
  return DECIDED.has(plan.status) && plan.decided_at ? `on ${dateTime(plan.decided_at)}` : ''
}

export function HouseholdPlans({ plans, current }: { plans: PlanSummary[]; current: string | null }) {
  const listed = plansToList(plans, current)
  if (listed.length === 0) return null
  return (
    <section aria-labelledby="hh-plans">
      <h2 id="hh-plans">Plans for this household</h2>
      <table className="table">
        <caption>Each run makes a new plan. The queue shows the newest. An earlier plan stays here, with its decision and its drafts.</caption>
        <thead>
          <tr>
            <th scope="col">Plan</th>
            <th scope="col">Prepared</th>
            <th scope="col">Status</th>
            <th scope="col">What it recommends</th>
          </tr>
        </thead>
        <tbody>
          {listed.map((p) => (
            <tr key={p.plan_id}>
              <th scope="row">
                <Link to={`/plans/${p.plan_id}`} className="mono">
                  {p.plan_id}
                </Link>{' '}
                {p.plan_id === current ? <Tag plain>In the queue</Tag> : <Tag plain>Earlier plan</Tag>}
              </th>
              <td>{dateTime(p.created_at)}</td>
              <td>
                <LaneTag lane={p.lane} /> <StatusTag status={p.status} />
                {decisionLine(p) && <span className="muted"> {decisionLine(p)}</span>}
              </td>
              <td>{tidy(p.headline)}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}
