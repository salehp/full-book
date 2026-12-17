// The projection: what the household is worth at this bank over 20 years if
// nothing changes, against the plan. Drawn by hand in SVG. The two lines differ
// by dash as well as colour, each is named at its end, and a table view exists.

import { useId, useState, type PointerEvent } from 'react'
import type { Profile, Projection } from '../../api/types'
import { money, moneyCompact, percent, tidy } from '../../lib/format'

const W = 760
const H = 300
const PAD = { top: 26, right: 148, bottom: 40, left: 56 }

/** A round step that splits the axis into three to five parts. */
function niceStep(max: number): number {
  const rough = max / 4
  const power = 10 ** Math.floor(Math.log10(rough))
  const options = [1, 2, 2.5, 5, 10].map((m) => m * power)
  return options.find((step) => step >= rough) ?? 10 * power
}

export function ProjectionChart({ projection, goals }: { projection: Projection; goals: Profile['goals'] }) {
  const titleId = useId()
  const [hover, setHover] = useState<number | null>(null)
  const { baseline, proposed } = projection
  const n = Math.min(baseline.length, proposed.length)
  if (n < 2) return null

  const highest = Math.max(1, ...baseline.map((p) => p.total), ...proposed.map((p) => p.total))
  const tickStep = niceStep(highest)
  const top = Math.ceil(highest / tickStep) * tickStep
  const innerW = W - PAD.left - PAD.right
  const innerH = H - PAD.top - PAD.bottom
  const x = (i: number) => PAD.left + (i / (n - 1)) * innerW
  const y = (v: number) => PAD.top + innerH - (v / top) * innerH
  const path = (points: typeof baseline) => points.slice(0, n).map((p, i) => `${i === 0 ? 'M' : 'L'}${x(i).toFixed(1)},${y(p.total).toFixed(1)}`).join(' ')
  const ticks = Array.from({ length: Math.round(top / tickStep) + 1 }, (_, i) => i * tickStep)
  const years = baseline.slice(0, n).map((p, i) => ({ i, ...p })).filter((p) => p.i % 5 === 0)

  const lastB = baseline[n - 1]!
  const lastP = proposed[n - 1]!
  // Keep the two end labels at least 30px apart so they never overlap.
  let labelP = y(lastP.total)
  let labelB = y(lastB.total)
  if (Math.abs(labelP - labelB) < 30) {
    const mid = (labelP + labelB) / 2
    const up = lastP.total >= lastB.total
    labelP = mid + (up ? -15 : 15)
    labelB = mid + (up ? 15 : -15)
  }

  const firstYear = baseline[0]!.year
  const goalMarks = projection.goal_results
    .map((g) => {
      const goal = goals.find((x) => x.goal_id === g.goal_id)
      const year = goal ? Number(goal.target_date.slice(0, 4)) : null
      return { ...g, year, i: year != null ? year - firstYear : -1 }
    })
    .filter((g) => g.i >= 0 && g.i < n)

  const onMove = (e: PointerEvent<SVGRectElement>) => {
    const box = e.currentTarget.getBoundingClientRect()
    const ratio = (e.clientX - box.left) / box.width
    setHover(Math.max(0, Math.min(n - 1, Math.round(ratio * (n - 1)))))
  }

  const hb = hover != null ? baseline[hover] : undefined
  const hp = hover != null ? proposed[hover] : undefined
  const tipLeft = hover != null ? (x(hover) / W) * 100 : 0

  return (
    <figure className="chart">
      <figcaption id={titleId}>
        <strong>Deposits and investments at this bank, over {n - 1} years</strong>
        <span>
          In {lastP.year} the plan projects {money(lastP.total)}, against {money(lastB.total)} if nothing changes.
        </span>
      </figcaption>
      <div className="chart__plot">
        <svg viewBox={`0 0 ${W} ${H}`} role="img" aria-labelledby={titleId} onPointerLeave={() => setHover(null)}>
          {ticks.map((t) => (
            <g key={t}>
              <line x1={PAD.left} x2={W - PAD.right} y1={y(t)} y2={y(t)} className={t === 0 ? 'chart__axis' : 'chart__grid'} />
              <text x={PAD.left - 10} y={y(t) + 4} textAnchor="end" className="chart__tick">
                {moneyCompact(t)}
              </text>
            </g>
          ))}
          {years.map((p) => (
            <g key={p.year}>
              <text x={x(p.i)} y={H - PAD.bottom + 18} textAnchor="middle" className="chart__tick">
                {p.year}
              </text>
              <text x={x(p.i)} y={H - PAD.bottom + 32} textAnchor="middle" className="chart__tick chart__tick--minor">
                age {p.age}
              </text>
            </g>
          ))}
          {goalMarks.map((g, k) => (
            <g key={g.goal_id}>
              <line x1={x(g.i)} x2={x(g.i)} y1={PAD.top - 4} y2={H - PAD.bottom} className="chart__goal" />
              <text x={x(g.i) + (g.i > n - 6 ? -6 : 6)} y={PAD.top + 6 + k * 14} textAnchor={g.i > n - 6 ? 'end' : 'start'} className="chart__goal-label">
                {g.label}
              </text>
            </g>
          ))}
          <path d={path(baseline)} className="chart__line chart__line--baseline" />
          <path d={path(proposed)} className="chart__line chart__line--proposed" />

          <circle cx={x(n - 1)} cy={y(lastP.total)} r="4" className="chart__dot chart__dot--proposed" />
          <circle cx={x(n - 1)} cy={y(lastB.total)} r="4" className="chart__dot chart__dot--baseline" />
          <text x={x(n - 1) + 12} y={labelP - 3} className="chart__end">
            With this plan
          </text>
          <text x={x(n - 1) + 12} y={labelP + 11} className="chart__end chart__end--value">
            {money(lastP.total)}
          </text>
          <text x={x(n - 1) + 12} y={labelB - 3} className="chart__end">
            If nothing changes
          </text>
          <text x={x(n - 1) + 12} y={labelB + 11} className="chart__end chart__end--value">
            {money(lastB.total)}
          </text>

          {hover != null && hb && hp && (
            <g aria-hidden="true">
              <line x1={x(hover)} x2={x(hover)} y1={PAD.top} y2={H - PAD.bottom} className="chart__cross" />
              <circle cx={x(hover)} cy={y(hb.total)} r="4.5" className="chart__dot chart__dot--baseline" />
              <circle cx={x(hover)} cy={y(hp.total)} r="4.5" className="chart__dot chart__dot--proposed" />
            </g>
          )}
          <rect x={PAD.left} y={PAD.top} width={innerW} height={innerH} fill="transparent" onPointerMove={onMove} onPointerDown={onMove} />
        </svg>
        {hover != null && hb && hp && (
          <div className={`chart__tip${tipLeft > 55 ? ' chart__tip--left' : ''}`} style={{ left: `${tipLeft}%` }} role="status">
            <p className="chart__tip-year">
              {hp.year} <span>age {hp.age}</span>
            </p>
            <p>
              <i className="chart__key chart__key--proposed" /> With this plan <b className="num">{money(hp.total)}</b>
            </p>
            <p>
              <i className="chart__key chart__key--baseline" /> If nothing changes <b className="num">{money(hb.total)}</b>
            </p>
            <p className="chart__tip-diff">
              Difference <b className="num">{money(hp.total - hb.total)}</b>
            </p>
          </div>
        )}
      </div>

      {projection.goal_results.length > 0 && (
        <ul className="goals" aria-label="Chance of meeting each goal">
          {projection.goal_results.map((g) => (
            <li key={g.goal_id}>
              <span className="goals__label">{g.label}</span>
              <span className="goals__bars" aria-hidden="true">
                <span className="goals__bar goals__bar--baseline" style={{ width: `${g.probability_baseline * 100}%` }} />
                <span className="goals__bar goals__bar--proposed" style={{ width: `${g.probability_proposed * 100}%` }} />
              </span>
              <span className="goals__values">
                <span className="num">{percent(g.probability_baseline)}</span> chance if nothing changes, <strong className="num">{percent(g.probability_proposed)}</strong> with this plan
              </span>
            </li>
          ))}
        </ul>
      )}

      <details className="chart__table">
        <summary>Show the figures as a table</summary>
        <table>
          <thead>
            <tr>
              <th scope="col">Year</th>
              <th scope="col">Age</th>
              <th scope="col" className="amount">
                If nothing changes
              </th>
              <th scope="col" className="amount">
                With this plan
              </th>
            </tr>
          </thead>
          <tbody>
            {years.map((p) => (
              <tr key={p.year}>
                <td className="mono">{p.year}</td>
                <td className="mono">{p.age}</td>
                <td className="mono amount">{money(p.total)}</td>
                <td className="mono amount">{money(proposed[p.i]!.total)}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </details>
      <p className="chart__method">
        {tidy(projection.method).replace(/[.\s]+$/, '')}. Computed by the planning engine, not by the model. Seed <span className="mono">{projection.seed}</span>, projection{' '}
        <span className="mono">{projection.projection_id}</span>. A projection is not a promise.
      </p>
    </figure>
  )
}
