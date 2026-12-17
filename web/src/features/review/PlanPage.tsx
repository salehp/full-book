// Plan review: the core screen. The plan is on the left with a citation on
// every sentence. The record behind the selected sentence, the policy checks
// and the audit trail of the plan are on the right.

import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useParams } from 'react-router'
import { api } from '../../api/client'
import { usePlan, useStatus, useValidateEdits } from '../../api/hooks'
import type { EditValidationResponse, PlanDetail } from '../../api/types'
import { AgentLabel, Button, ButtonLink, Cite, ErrorState, Eyebrow, LaneTag, Loading, Note, StatusTag, Tag } from '../../brand'
import { buildCitationIndex } from '../../lib/citations'
import { date, dateTime, duration, money, plural, tidy } from '../../lib/format'
import { insightLabel, laneMeaning, riskLabel } from '../../lib/labels'
import { usePageTitle } from '../../lib/usePageTitle'
import { useAsk, useAskScope } from '../ask/AskContext'
import { ApproveDialog, DocumentDialog, RejectDialog } from './Decision'
import { approver, describeEdit, droppedBy, flaggedItems, isOpened, toEdits, type Drafts, type Selection } from './model'
import { ProjectionChart } from './ProjectionChart'
import { RecommendationCard } from './RecommendationCard'
import { removedAfterEdit, whatWasReleased } from './release'
import { SidePanel, type Tab } from './SidePanel'
import { SentenceButton, StatementLine } from './StatementLine'

// One review.opened call per plan and page load, even if React mounts twice.
const reported = new Set<string>()

function Review({ detail }: { detail: PlanDetail }) {
  const { plan, evidence, profile, insights } = detail
  usePageTitle(plan.household_name)
  useAskScope(plan.household_id, plan.plan_id, plan.household_name)
  const ask = useAsk()
  const validate = useValidateEdits(plan.plan_id)
  const status = useStatus()

  const index = useMemo(() => buildCitationIndex(plan), [plan])
  const flags = useMemo(() => flaggedItems(plan), [plan])
  const [startedAt] = useState(() => Date.now())
  const [tab, setTab] = useState<Tab>('evidence')
  const [selection, setSelection] = useState<Selection | null>(null)
  const [opened, setOpened] = useState<Set<string>>(new Set())
  const [openedRefs, setOpenedRefs] = useState<Set<string>>(new Set())
  const [checksSeen, setChecksSeen] = useState(false)
  const [drafts, setDrafts] = useState<Drafts>({})
  const [editing, setEditing] = useState<string | null>(null)
  const [validation, setValidation] = useState<{ pending: boolean; response: EditValidationResponse | null; error: string | null }>({ pending: false, response: null, error: null })
  const [dialog, setDialog] = useState<'approve' | 'reject' | 'document' | 'invitation' | null>(null)
  // Counts the presses of "See the approval in the audit trail". Each one brings the row into view again.
  const [showDecision, setShowDecision] = useState(0)

  const reviewable = plan.status === 'ready'
  // Rule R8 on the server decides who may approve. The screen says it before the click.
  const who = approver(plan, status.data?.user)
  const edits = useMemo(() => toEdits(plan, drafts), [plan, drafts])
  const editsKey = JSON.stringify(edits)

  useEffect(() => {
    if (!reviewable || reported.has(plan.plan_id)) return
    reported.add(plan.plan_id)
    void api.reviewOpened(plan.plan_id).catch(() => reported.delete(plan.plan_id))
  }, [plan.plan_id, reviewable])

  // Every change to an edit is checked against policy at once.
  const mutate = validate.mutate
  const latest = useRef(0)
  useEffect(() => {
    const toCheck = edits.filter((e) => e.field !== 'remove')
    if (toCheck.length === 0) {
      setValidation({ pending: false, response: null, error: null })
      return
    }
    const ticket = ++latest.current
    setValidation((v) => ({ ...v, pending: true, error: null }))
    const timer = setTimeout(() => {
      mutate(
        { edits },
        {
          onSuccess: (response) => ticket === latest.current && setValidation({ pending: false, response, error: null }),
          onError: (error) => ticket === latest.current && setValidation({ pending: false, response: null, error: error.message }),
        },
      )
    }, 350)
    return () => clearTimeout(timer)
    // `edits` is rebuilt on every render. Its content is what matters.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [editsKey, mutate])

  const select = (next: Selection | null) => {
    setSelection(next)
    if (!next) return
    setTab('evidence')
    setOpened((prev) => new Set(prev).add(next.key))
    setOpenedRefs((prev) => new Set([...prev, ...next.refs]))
  }

  const showTab = (next: Tab) => {
    setTab(next)
    if (next === 'checks') setChecksSeen(true)
    // Leaving the audit trail forgets the request to show the decision, so coming back starts at the top.
    if (next !== 'activity') setShowDecision(0)
  }

  const openRefusal = (key: string) => {
    setOpened((prev) => new Set(prev).add(key))
    showTab('checks')
    requestAnimationFrame(() => document.getElementById(`check-${key}`)?.scrollIntoView({ block: 'center', behavior: 'smooth' }))
  }

  // "Show me" in the approve dialog goes to the item and opens it, as a click would.
  const showFlag = (key: string) => {
    setDialog(null)
    requestAnimationFrame(() => {
      const el = document.getElementById(key)
      el?.scrollIntoView({ block: 'center' })
      const target = el?.querySelector<HTMLElement>('[role="button"], button')
      target?.focus({ preventScroll: true })
      target?.click()
    })
  }

  // "On hold" and "Held" say the same thing. One tag is enough.
  const statusSaysLane = (plan.lane === 'hold' && plan.status === 'held') || (plan.lane === 'data_request' && plan.status === 'needs_data')
  const openedFlags = flags.filter((f) => isOpened(f, opened)).length
  const editRefused = validation.response != null && !validation.response.allowed
  const approval = plan.approval
  const released = whatWasReleased(plan)
  const removed = plan.removed_after_edit
  const sheet = plan.balance_sheet
  const statementProps = { index, evidence, selection, onSelect: select }

  return (
    <div className="page page--plan">
      <div className="plan">
        <article className="plan__doc">
          <p className="crumbs">
            <Link to="/">Morning queue</Link> <span aria-hidden="true">/</span> Plan review
          </p>
          <header className="plan__head">
            <Eyebrow>
              {reviewable ? 'Plan for review' : 'Plan'} · version {plan.version} · <span className="mono">{plan.plan_id}</span>
            </Eyebrow>
            <h1>{plan.household_name}</h1>
            <p className="plan__tags">
              <LaneTag lane={plan.lane} />
              {!statusSaysLane && <StatusTag status={plan.status} />}
              {plan.model.scripted && (
                <Tag plain>Written by the scripted model</Tag>
              )}
              {plan.score && <span className="plan__score">Priority score <strong className="num">{Math.round(plan.score.score)}</strong> of 100</span>}
            </p>
            <p className="plan__facts">
              {profile.city}. {profile.members.filter((m) => m.role !== 'dependent').map((m) => `${m.name}, ${m.age}`).join(' and ')}. {riskLabel[profile.risk_tolerance]} risk tolerance. Customer record reviewed {date(profile.kyc_reviewed_on)}.{' '}
              <Link to={`/households/${plan.household_id}`}>Open the household</Link>
            </p>
            {insights.length > 0 && (
              <p className="plan__why">
                <AgentLabel>Why this household</AgentLabel>
                <span>{insights.map((i) => `${insightLabel(i.kind)}: ${tidy(i.headline)}.`).join(' ')}</span>
              </p>
            )}
          </header>

          {plan.status === 'released' || plan.status === 'approved' ? (
            <Note tone="pass" role="status">
              <strong>
                Released on {dateTime(approval?.created_at)} by {approval?.approver.name ?? 'the advisor'}.
              </strong>{' '}
              {approval && `Review time ${duration(approval.review_seconds * 1000)}. `}
              The plan document{plan.invite_draft_id ? ' and the meeting invitation draft are' : ' is'} released to the advisor. Nothing was sent to the customer.
              {approval && (
                <dl className="plan__approval">
                  <div>
                    <dt>Approved by</dt>
                    <dd>
                      {approval.approver.name}, {approval.approver.title}
                    </dd>
                  </div>
                  <div>
                    <dt>Edits</dt>
                    <dd>{approval.edits.length === 0 ? 'None' : approval.edits.map((e) => describeEdit(e, plan.recommendations)).join('. ')}</dd>
                  </div>
                  {approval.reason && (
                    <div>
                      <dt>Note</dt>
                      <dd>{approval.reason}</dd>
                    </div>
                  )}
                  <div>
                    <dt>What was reviewed</dt>
                    <dd>
                      {released ? released.reviewed : `Version ${approval.reviewed_version ?? approval.version}`} <span className="mono muted">{approval.reviewed_draft_ids.join(', ')}</span>
                    </dd>
                  </div>
                  {released && (
                    <div>
                      <dt>What was released</dt>
                      <dd>
                        {released.released} <span className="mono muted">{released.releasedIds.join(', ')}</span>
                      </dd>
                    </div>
                  )}
                  {approval.rule_results.length > 0 && (
                    <div>
                      <dt>Allowed by</dt>
                      <dd>
                        {approval.rule_results.map((r) => tidy(r.message)).join(' ')} <span className="mono muted">rule book {approval.rulebook_version}</span>
                      </dd>
                    </div>
                  )}
                  <div>
                    <dt>Approval record</dt>
                    <dd className="mono">{approval.approval_id}</dd>
                  </div>
                </dl>
              )}
              <p className="plan__after">
                <Button small onClick={() => setDialog('document')}>
                  Read the released plan document
                </Button>
                {plan.invite_draft_id && (
                  <Button small onClick={() => setDialog('invitation')}>
                    Read the released meeting invitation draft
                  </Button>
                )}
                <Button
                  small
                  variant="quiet"
                  onClick={() => {
                    showTab('activity')
                    setShowDecision((n) => n + 1)
                  }}
                >
                  See the approval in the audit trail
                </Button>
              </p>
            </Note>
          ) : plan.status === 'rejected' ? (
            <Note tone="refusal" role="status">
              <strong>
                Rejected on {dateTime(approval?.created_at)} by {approval?.approver.name ?? 'the advisor'}.
              </strong>{' '}
              Nothing was released. Reason: {approval?.reason ?? 'none given'}
            </Note>
          ) : plan.lane === 'data_request' ? (
            <Note tone="data" role="status">
              <strong>This plan cannot be approved.</strong> {plan.lane_reasons.map(tidy).join(' ')} When the customer record is up to date, prepare the plan again.
            </Note>
          ) : plan.lane === 'hold' ? (
            <Note role="status">
              <strong>This plan cannot be approved.</strong> {plan.lane_reasons.map(tidy).join(' ')} The plan is kept so it is ready if the customer gets in touch.
            </Note>
          ) : plan.status === 'failed' || plan.status === 'drafting' ? (
            <Note tone="wait" role="status">
              {plan.status === 'failed' ? 'The run that wrote this plan failed. Prepare the plan again.' : 'The agent is still drafting this plan.'} <Link to={`/runs/${plan.run_id}`}>Open the run</Link>
            </Note>
          ) : (
            <Note tone={plan.lane === 'full_review' ? 'wait' : undefined}>
              <strong>{plan.lane === 'full_review' ? 'Full review.' : 'Fast lane.'}</strong> {plan.lane_reasons.map(tidy).join(' ') || laneMeaning[plan.lane]}
              {who.needsSupervisor && (
                <p className="plan__approver" data-testid="needs-supervisor">
                  <strong>Only a supervisor can approve this plan.</strong>{' '}
                  {who.mayApprove
                    ? 'You are acting as the supervisor, so you can approve it. An approval note is required.'
                    : 'As an advisor you can read it, edit it and reject it. To approve it, choose "Act as the supervisor" at the bottom left.'}
                </p>
              )}
            </Note>
          )}

          {plan.dropped_statements.length > 0 && (
            <Note tone="refusal" role="status">
              <strong>
                The evidence check dropped {plural(plan.dropped_statements.length, 'statement')} from this plan.
              </strong>{' '}
              {plan.dropped_statements.length === 1 ? 'It is' : 'They are'} not shown as fact anywhere in the plan. <a href="#sec-dropped">See what was dropped and why</a>
            </Note>
          )}

          <section className="plan__section" aria-labelledby="sec-summary">
            <h2 id="sec-summary">Summary</h2>
            <div className="plan__summary">
              {plan.summary.map((s) => (
                <StatementLine key={s.statement_id} statement={s} {...statementProps} opened={opened.has(`s:${s.statement_id}`)} />
              ))}
              {plan.summary.length === 0 && <p className="muted">The agent wrote no summary.</p>}
            </div>
          </section>

          {sheet && (
            <section className="plan__section" aria-labelledby="sec-sheet">
              <h2 id="sec-sheet">Balance sheet</h2>
              <table className="sheet">
                <tbody>
                  {sheet.lines.map((line, i) => {
                    const key = `l:${i}`
                    const selected = selection?.key === key
                    const base = { key, quote: `${tidy(line.label)}: ${money(line.amount)}`, refs: line.refs }
                    return (
                      <tr key={key} id={key} className={`${selected ? 'is-selected' : ''}${line.inferred ? ' is-inferred' : ''}`}>
                        <th scope="row">
                          <SentenceButton pressed={selected} onPress={() => select(base)}>
                            {tidy(line.label)}
                          </SentenceButton>
                          {line.refs.map((ref) => {
                            const n = index.numberOf(ref)
                            return n == null ? null : <Cite key={ref} number={n} label={tidy(evidence[ref]?.label ?? 'Record')} pressed={selected && selection?.focus === ref} onClick={() => select({ ...base, focus: ref })} />
                          })}
                          {line.inferred && (
                            <>
                              {' '}
                              <Tag tone="brass" plain>
                                Inferred, confirm with the customer
                              </Tag>
                            </>
                          )}
                        </th>
                        <td className="mono amount">{money(line.amount)}</td>
                      </tr>
                    )
                  })}
                </tbody>
                <tfoot>
                  <tr>
                    <th scope="row">Net at this bank, after liabilities</th>
                    <td className="mono amount">{money(sheet.deposits + sheet.investments_at_bank - sheet.liabilities)}</td>
                  </tr>
                </tfoot>
              </table>
              {sheet.estimated_held_away > 0 && <p className="sheet__note">Money held elsewhere is an estimate from transfers the bank can see. It is not in the net figure.</p>}
            </section>
          )}

          <section className="plan__section" aria-labelledby="sec-findings">
            <h2 id="sec-findings">What the agent found</h2>
            <ul className="plan__findings">
              {plan.findings.map((s) => (
                <StatementLine key={s.statement_id} as="li" statement={s} {...statementProps} opened={opened.has(`s:${s.statement_id}`)} />
              ))}
            </ul>
            {plan.findings.length === 0 && <p className="muted">No findings.</p>}
          </section>

          <section className="plan__section" aria-labelledby="sec-recs">
            <h2 id="sec-recs">Recommendations</h2>
            {plan.recommendations.length === 0 ? (
              <p className="muted">This plan has no recommendations.</p>
            ) : (
              <ol className="recs">
                {plan.recommendations.map((rec, i) => (
                  <RecommendationCard
                    key={rec.recommendation_id}
                    number={i + 1}
                    rec={rec}
                    {...statementProps}
                    opened={opened}
                    onOpenRefusal={openRefusal}
                    onShowChecks={() => showTab('checks')}
                    editable={reviewable && rec.kind !== 'request_data'}
                    editing={editing === rec.recommendation_id}
                    onEditing={(on) => setEditing(on ? rec.recommendation_id : null)}
                    draft={drafts[rec.recommendation_id]}
                    onDraft={(d) =>
                      setDrafts((prev) => {
                        const next = { ...prev }
                        if (d) next[rec.recommendation_id] = d
                        else delete next[rec.recommendation_id]
                        return next
                      })
                    }
                    validation={validation}
                  />
                ))}
              </ol>
            )}
          </section>

          {plan.projection && (
            <section className="plan__section" aria-labelledby="sec-projection">
              <h2 id="sec-projection">Projection</h2>
              <ProjectionChart projection={plan.projection} goals={profile.goals} />
            </section>
          )}

          {plan.open_questions.length > 0 && (
            <section className="plan__section plan__questions" aria-labelledby="sec-questions">
              <div className="section-head">
                <h2 id="sec-questions">Questions the agent has for you</h2>
                <AgentLabel>{plural(plan.open_questions.length, 'open question')}</AgentLabel>
              </div>
              <p className="muted">The agent could not settle these from the records. Each one is worth raising with the customer.</p>
              <ol>
                {plan.open_questions.map((q) => (
                  <StatementLine key={q.statement_id} as="li" statement={q} {...statementProps} opened={opened.has(`s:${q.statement_id}`)} />
                ))}
              </ol>
            </section>
          )}

          {plan.dropped_statements.length > 0 && (
            <section className="plan__section" aria-labelledby="sec-dropped">
              <div className="section-head">
                <h2 id="sec-dropped">Dropped by the evidence check</h2>
                <Tag tone="brass" plain>
                  {plural(plan.dropped_statements.length, 'statement')}
                </Tag>
              </div>
              <p className="muted">
                The agent wrote {plan.dropped_statements.length === 1 ? 'this statement' : 'these statements'}. The evidence check dropped {plan.dropped_statements.length === 1 ? 'it' : 'them'} before you saw the plan, and {plan.dropped_statements.length === 1 ? 'it is' : 'they are'} kept here with the reason. A plan with a dropped statement goes to full review.
              </p>
              <ul className="dropped">
                {plan.dropped_statements.map((d) => (
                  <li key={d.statement.statement_id}>
                    <s>{tidy(d.statement.text)}</s>
                    <p>
                      <strong>{droppedBy(d.reason) === 'code' ? 'Dropped by a check in code.' : 'Dropped by the checker agent.'}</strong> {tidy(d.reason.charAt(0).toUpperCase() + d.reason.slice(1))}
                      {/[.!?]$/.test(d.reason) ? '' : '.'}
                    </p>
                  </li>
                ))}
              </ul>
            </section>
          )}

          {removed.length > 0 && (
            // Not the evidence check's doing, so no refusal banner and no "dropped" wording.
            <section className="plan__section" aria-labelledby="sec-removed">
              <div className="section-head">
                <h2 id="sec-removed">Removed after the edit</h2>
                <Tag plain>{plural(removed.length, 'statement')}</Tag>
              </div>
              <p className="muted">{removedAfterEdit(removed.length, approval?.approver.name)}</p>
              <ul className="dropped">
                {removed.map((d) => (
                  <li key={d.statement.statement_id}>
                    <s>{tidy(d.statement.text)}</s>
                  </li>
                ))}
              </ul>
            </section>
          )}
        </article>

        <SidePanel plan={plan} evidence={evidence} index={index} tab={tab} onTab={showTab} selection={selection} onSelect={select} onOpenRefusal={openRefusal} showDecision={showDecision} />
      </div>

      <footer className="decide" aria-label="Decision">
        <div className="decide__status">
          {reviewable ? (
            <>
              <p>
                {flags.length === 0 ? (
                  'Nothing on this plan is flagged.'
                ) : (
                  <>
                    <strong>
                      {openedFlags} of {flags.length}
                    </strong>{' '}
                    flagged items opened
                  </>
                )}
                {edits.length > 0 && (
                  <>
                    {' '}
                    · <strong>{plural(edits.length, 'edit')}</strong> {editRefused ? 'refused by policy' : validation.pending ? 'being checked' : 'ready'}
                  </>
                )}
                {openedFlags < flags.length && <span className="muted">. Open each inference, refusal and open question before approval.</span>}
              </p>
              <span className="decide__meter" aria-hidden="true">
                <span style={{ width: `${flags.length ? (openedFlags / flags.length) * 100 : 100}%` }} />
              </span>
            </>
          ) : (
            <p>{plan.status === 'released' || plan.status === 'approved' ? 'This plan is released.' : plan.status === 'rejected' ? 'This plan was rejected.' : 'This plan cannot be approved.'}</p>
          )}
        </div>
        <Button variant="quiet" onClick={() => ask.setOpen(true)}>
          Ask about this plan
        </Button>
        {plan.draft_id && !reviewable && (
          <Button onClick={() => setDialog('document')}>Read the plan document</Button>
        )}
        {plan.invite_draft_id && !reviewable && plan.status !== 'released' && (
          <Button onClick={() => setDialog('invitation')}>Read the meeting invitation draft</Button>
        )}
        {!reviewable && <ButtonLink to="/">Back to the queue</ButtonLink>}
        {reviewable && (
          <>
            <Button variant="danger" onClick={() => setDialog('reject')}>
              Reject
            </Button>
            <Button
              variant="primary"
              disabled={editRefused || validation.pending || !who.mayApprove}
              title={who.mayApprove ? undefined : 'Only a supervisor can approve a plan in full review.'}
              onClick={() => setDialog('approve')}
            >
              {who.mayApprove ? 'Review and approve' : 'Needs a supervisor'}
            </Button>
          </>
        )}
      </footer>

      <ApproveDialog
        open={dialog === 'approve'}
        onClose={() => setDialog(null)}
        plan={plan}
        edits={edits}
        flags={flags}
        opened={opened}
        openedRefs={[...openedRefs]}
        checksSeen={checksSeen}
        startedAt={startedAt}
        onShowFlag={showFlag}
        onShowChecks={() => {
          setDialog(null)
          showTab('checks')
        }}
      />
      <RejectDialog open={dialog === 'reject'} onClose={() => setDialog(null)} plan={plan} startedAt={startedAt} />
      <DocumentDialog open={dialog === 'document'} onClose={() => setDialog(null)} plan={plan} />
      <DocumentDialog open={dialog === 'invitation'} onClose={() => setDialog(null)} plan={plan} kind="meeting_invite" />
    </div>
  )
}

export function PlanPage() {
  const { planId = '' } = useParams()
  const plan = usePlan(planId)
  if (plan.isPending) {
    return (
      <div className="page">
        <Loading label="Loading the plan" lines={7} />
      </div>
    )
  }
  if (plan.error) {
    return (
      <div className="page">
        <ErrorState error={plan.error} what="this plan" onRetry={() => void plan.refetch()} />
        <ButtonLink to="/">Back to the morning queue</ButtonLink>
      </div>
    )
  }
  // A new key gives a fresh review, with its own clock, for each plan.
  return <Review key={plan.data.plan.plan_id} detail={plan.data} />
}
