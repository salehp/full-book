// The right-hand panel of the review screen: the evidence behind the selected
// sentence, every policy check with the numbers it used, and the audit
// trail of this plan.

import { useEffect, useRef } from 'react'
import { Link } from 'react-router'
import { usePlanAudit } from '../../api/hooks'
import type { Evidence, Plan, RuleResult } from '../../api/types'
import { Button, ErrorState, Eyebrow, Loading, Note } from '../../brand'
import type { CitationIndex } from '../../lib/citations'
import { droppedSentences } from '../../lib/events'
import { cost, count, date, duration, plural, tidy } from '../../lib/format'
import { laneLabel, laneMeaning, words } from '../../lib/labels'
import { EventRow } from '../audit/EventRow'
import { refusedProposal, type Selection } from './model'
import { decisionIndex } from './release'
import { RuleResultView } from './RuleResultView'

export type Tab = 'evidence' | 'checks' | 'activity'

interface Props {
  plan: Plan
  evidence: Record<string, Evidence>
  index: CitationIndex
  tab: Tab
  onTab: (tab: Tab) => void
  selection: Selection | null
  onSelect: (selection: Selection | null) => void
  onOpenRefusal: (key: string) => void
  /** Goes up by one each time the screen asks to see the decision. The audit trail tab then brings that row into view. */
  showDecision?: number
}

function RecordCard({ evidence, number, focus }: { evidence: Evidence; number: number | undefined; focus: boolean }) {
  return (
    <li className={`record${focus ? ' is-focus' : ''}`}>
      <div className="record__head">
        {number != null && (
          <span className="fb-cite" aria-label={`Record ${number}`}>
            {number}
          </span>
        )}
        <span className="record__label">{tidy(evidence.label)}</span>
      </div>
      <p className="record__value">{tidy(evidence.value)}</p>
      <dl className="record__meta">
        <div>
          <dt>Source system</dt>
          <dd>{words(evidence.source)} gateway</dd>
        </div>
        <div>
          <dt>As of</dt>
          <dd>{date(evidence.as_of)}</dd>
        </div>
        <div>
          <dt>Record</dt>
          <dd className="mono">{evidence.ref}</dd>
        </div>
      </dl>
    </li>
  )
}

function EvidenceTab({ evidence, index, selection, onSelect }: Pick<Props, 'evidence' | 'index' | 'selection' | 'onSelect'>) {
  if (!selection) {
    return (
      <div className="side__pane">
        <p className="side__hint">Select a statement, or one of its numbers, to see the record behind it.</p>
        <Eyebrow>{plural(index.order.length, 'record')} this plan cites</Eyebrow>
        <ol className="record-list">
          {index.order.map((ref) => {
            const e = evidence[ref]
            return (
              <li key={ref}>
                <button type="button" onClick={() => onSelect({ key: `r:${ref}`, quote: e ? tidy(e.label) : ref, refs: [ref], focus: ref })}>
                  <span className="fb-cite" aria-hidden="true">
                    {index.numberOf(ref)}
                  </span>
                  <span>{e ? tidy(e.label) : ref}</span>
                  <span className="record-list__source">{e ? words(e.source) : 'missing'}</span>
                </button>
              </li>
            )
          })}
        </ol>
      </div>
    )
  }
  const ordered = selection.focus ? [selection.focus, ...selection.refs.filter((r) => r !== selection.focus)] : selection.refs
  return (
    <div className="side__pane">
      <div className="side__quote">
        <Eyebrow>Evidence for</Eyebrow>
        <blockquote>{selection.quote}</blockquote>
      </div>
      {ordered.length === 0 ? (
        <Note tone="refusal">This statement cites no record.</Note>
      ) : (
        <ul className="records">
          {ordered.map((ref) => {
            const e = evidence[ref]
            return e ? (
              <RecordCard key={ref} evidence={e} number={index.numberOf(ref)} focus={ref === selection.focus && selection.refs.length > 1} />
            ) : (
              <li key={ref} className="record">
                <Note tone="refusal">
                  The record <span className="mono">{ref}</span> was not read during this run.
                </Note>
              </li>
            )
          })}
        </ul>
      )}
      <Button small variant="quiet" onClick={() => onSelect(null)}>
        Show all records
      </Button>
    </div>
  )
}

function ChecksTab({ plan, evidence, onOpenRefusal }: Pick<Props, 'plan' | 'evidence' | 'onOpenRefusal'>) {
  const all = plan.recommendations.flatMap((r) => [...r.rule_results, ...r.denied_attempts])
  const refused = plan.recommendations.reduce((sum, r) => sum + r.denied_attempts.length, 0)
  return (
    <div className="side__pane">
      <div className="side__lane">
        <Eyebrow>Lane: {laneLabel[plan.lane]}</Eyebrow>
        <p>{laneMeaning[plan.lane]}</p>
        {plan.lane_reasons.length > 0 && (
          <ul>
            {plan.lane_reasons.map((reason) => (
              <li key={reason}>{tidy(reason)}</li>
            ))}
          </ul>
        )}
      </div>
      <p className="side__hint">
        {plural(all.length, 'rule result')}, {refused === 0 ? 'no refusals' : plural(refused, 'refusal')}. Rules are code. They read the customer’s records themselves and do not trust a number quoted by the model.
      </p>
      {plan.recommendations.map((rec) => (
        <section key={rec.recommendation_id} className="side__group">
          <h3>{rec.title}</h3>
          {rec.denied_attempts.map((d: RuleResult, i) => (
            <div key={`d${i}`} id={`check-d:${rec.recommendation_id}:${i}`} className="side__refused" onClick={() => onOpenRefusal(`d:${rec.recommendation_id}:${i}`)}>
              <p className="side__refused-what">
                Refused earlier: <s>{refusedProposal(d)}</s>
              </p>
              <RuleResultView result={d} evidence={evidence} />
            </div>
          ))}
          {rec.rule_results.map((r, i) => (
            <RuleResultView key={`r${i}`} result={r} evidence={evidence} />
          ))}
          {rec.rule_results.length === 0 && rec.denied_attempts.length === 0 && <p className="muted">No rule applies to this recommendation.</p>}
        </section>
      ))}
      {plan.checker && (
        <section className="side__group">
          <h3>Evidence check</h3>
          <div className={`rule rule--${plan.checker.passed ? 'allow' : 'deny'}`}>
            <div className="rule__head">
              <span className="rule__outcome">{plan.checker.passed ? 'Passed' : 'Statements dropped'}</span>
              <span className="rule__title">
                {count(plan.checker.statements_checked)} statements checked, {count(plan.checker.statements_dropped)} dropped{plan.checker.statements_unconfirmed > 0 ? `, ${count(plan.checker.statements_unconfirmed)} of them because the checker gave no verdict` : ''}
              </span>
            </div>
            {plan.checker.notes.map((note) => (
              <p key={note} className="rule__message">
                {tidy(note)}
              </p>
            ))}
          </div>
        </section>
      )}
    </div>
  )
}

function ActivityTab({ plan, showDecision = 0 }: Pick<Props, 'plan' | 'showDecision'>) {
  const audit = usePlanAudit(plan.plan_id)
  const list = useRef<HTMLOListElement>(null)
  // The decision is the last of well over a hundred rows. When the screen asks for it, it is
  // scrolled to the middle of the panel and marked, and again when the rows are read again.
  const decisionAt = showDecision > 0 && audit.data ? decisionIndex(audit.data) : -1
  useEffect(() => {
    const row = decisionAt >= 0 ? list.current?.children[decisionAt] : undefined
    if (!(row instanceof HTMLElement)) return
    // Only the panel moves. The plan on the left stays where the reader left it.
    const pane = row.closest<HTMLElement>('.side__scroll')
    if (pane) pane.scrollTop += row.getBoundingClientRect().top - pane.getBoundingClientRect().top - (pane.clientHeight - row.offsetHeight) / 2
    else row.scrollIntoView({ block: 'center' })
    row.style.boxShadow = 'inset 3px 0 0 var(--green)'
    row.style.background = 'var(--green-tint)'
    return () => {
      row.style.boxShadow = ''
      row.style.background = ''
    }
  }, [decisionAt, showDecision])
  if (audit.isPending) return <Loading label="Loading the audit trail" />
  if (audit.error) return <ErrorState error={audit.error} what="the audit trail" onRetry={() => void audit.refetch()} />
  const events = audit.data
  const dropped = droppedSentences(events)
  const tokensIn = events.reduce((sum, e) => sum + (e.tokens_in ?? 0), 0)
  const tokensOut = events.reduce((sum, e) => sum + (e.tokens_out ?? 0), 0)
  const spend = events.reduce((sum, e) => sum + (e.cost_usd ?? 0), 0)
  const first = events[0]
  const lastAgent = events.findLast((e) => e.kind === 'approval.requested') ?? events.at(-1)
  const elapsed = first && lastAgent ? new Date(lastAgent.ts).getTime() - new Date(first.ts).getTime() : null
  return (
    <div className="side__pane">
      <p className="side__hint">
        {plural(events.length, 'event')}
        {elapsed != null && `. The agent took ${duration(elapsed)}`}
        {tokensIn + tokensOut > 0 ? `, ${count(tokensIn)} tokens in and ${count(tokensOut)} out, ${cost(spend)}.` : plan.model.scripted ? '. The scripted model uses no tokens.' : '.'} The audit trail cannot be edited.
      </p>
      <p>
        <Link to={`/runs/${plan.run_id}?replay=1`}>Replay this run step by step</Link>
      </p>
      <ol className="events events--compact" ref={list}>
        {events.map((e) => (
          <EventRow key={e.event_id} event={e} dropped={dropped} />
        ))}
      </ol>
    </div>
  )
}

export function SidePanel(props: Props) {
  const { tab, onTab, plan } = props
  const refusals = plan.recommendations.reduce((sum, r) => sum + r.denied_attempts.length, 0)
  const tabs: { id: Tab; label: string; count?: number }[] = [
    { id: 'evidence', label: 'Evidence' },
    { id: 'checks', label: 'Checks', count: refusals || undefined },
    { id: 'activity', label: 'Audit trail' },
  ]
  return (
    <aside className="side" aria-label="Evidence, checks and audit trail">
      <div className="fb-tabs" role="tablist" aria-label="Review panel">
        {tabs.map((t) => (
          <button key={t.id} type="button" role="tab" id={`tab-${t.id}`} aria-selected={tab === t.id} aria-controls="side-pane" className="fb-tab" onClick={() => onTab(t.id)}>
            {t.label}
            {t.count != null && <span className="fb-count fb-count--refusal">{plural(t.count, 'refusal')}</span>}
          </button>
        ))}
      </div>
      <div id="side-pane" role="tabpanel" aria-labelledby={`tab-${tab}`} className="side__scroll">
        {tab === 'evidence' && <EvidenceTab {...props} />}
        {tab === 'checks' && <ChecksTab {...props} />}
        {tab === 'activity' && <ActivityTab {...props} />}
      </div>
    </aside>
  )
}
