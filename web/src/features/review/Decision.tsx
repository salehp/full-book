// Approve and reject. Approving is a deliberate step: it lists what will be
// released, the advisor's edits and the flagged items, and it records how long
// the review took.

import { useState } from 'react'
import { ApiError } from '../../api/errors'
import { useApprove, usePlan, usePlanDraft, useReject } from '../../api/hooks'
import type { DraftKind, Edit, EditValidationResponse, Plan } from '../../api/types'
import { Button, Dialog, Loading, Note } from '../../brand'
import { duration, plural, tidy } from '../../lib/format'
import { refusalSentence } from '../../lib/labels'
import { Markdown } from '../../lib/markdown'
import { approveRequest, describeEdit, isOpened, type Flag } from './model'
import { approvalIsFor, versionToRelease } from './release'

const flagKind: Record<Flag['kind'], string> = { inferred: 'Inferred', refusal: 'Refusal', question: 'Open question' }

interface ApproveProps {
  open: boolean
  onClose: () => void
  plan: Plan
  edits: Edit[]
  flags: Flag[]
  opened: Set<string>
  openedRefs: string[]
  checksSeen: boolean
  startedAt: number
  onShowFlag: (key: string) => void
  onShowChecks: () => void
}

export function ApproveDialog({ open, onClose, plan, edits, flags, opened, openedRefs, checksSeen, startedAt, onShowFlag, onShowChecks }: ApproveProps) {
  const approve = useApprove(plan.plan_id)
  const draft = usePlanDraft(plan.plan_id, open)
  const invitation = usePlanDraft(plan.plan_id, open && plan.invite_draft_id != null, 'meeting_invite')
  const edited = edits.length > 0
  const [note, setNote] = useState('')
  // Read the clock when the dialog opens, not on every render.
  const [openedAt, setOpenedAt] = useState(startedAt)
  const [wasOpen, setWasOpen] = useState(false)
  if (open !== wasOpen) {
    setWasOpen(open)
    if (open) setOpenedAt(Date.now())
  }
  const fullReview = plan.lane === 'full_review'
  const unopened = flags.filter((f) => !isOpened(f, opened))
  const needsNote = fullReview && note.trim().length < 8
  const needsChecks = fullReview && !checksSeen
  const blocked = unopened.length > 0 || needsNote || needsChecks
  // The server may refuse an approval for four reasons, and each has its own words:
  // 403 this person may not approve a plan in this lane (rule R8);
  // 409 with rule results: an edit breaks a rule, or the customer's records changed;
  // 409 without: the plan on screen is not the stored one, or it cannot be approved at all.
  const failure = approve.error instanceof ApiError ? approve.error : null
  const refusal = failure && (failure.status === 403 || failure.status === 409) ? (failure.body as Partial<EditValidationResponse> | undefined) : undefined
  const denials = refusal?.results?.filter((r) => r.outcome === 'deny') ?? []
  const forbidden = failure?.status === 403
  const stale = failure?.status === 409 && denials.length === 0 && /open it again/i.test(failure.message)
  const current = usePlan(plan.plan_id)
  const reviewMs = Math.max(0, openedAt - startedAt)

  // The approval is for the version and the drafts on screen. The server checks both.
  const submit = () =>
    approve.mutate(approveRequest(plan, edits, note, Math.round((Date.now() - startedAt) / 1000), openedRefs), { onSuccess: onClose })

  return (
    <Dialog
      open={open}
      onClose={onClose}
      wide
      eyebrow={`${plan.household_name} · version ${plan.version}`}
      title="Approve and release"
      footer={
        <>
          <span className="decide__time">Review time so far: {duration(reviewMs)}. It is recorded with your approval.</span>
          <Button onClick={onClose}>Back to the plan</Button>
          <Button variant="primary" disabled={blocked || approve.isPending} onClick={submit}>
            {approve.isPending ? 'Releasing' : 'Approve and release'}
          </Button>
        </>
      }
    >
      <section>
        <h3>What will be released</h3>
        <ul className="decide__list">
          <li>
            <strong>The plan document</strong>
            {edited ? `, written again with your edits as version ${versionToRelease(plan, edits)}. As drafted: ` : ' '}
            <span className="mono muted">{plan.draft_id}</span>
          </li>
          {plan.invite_draft_id && (
            <li>
              <strong>The meeting invitation draft</strong>
              {edited ? `, written again for version ${versionToRelease(plan, edits)}. As drafted: ` : ' '}
              <span className="mono muted">{plan.invite_draft_id}</span>
            </li>
          )}
        </ul>
        <p className="muted">{approvalIsFor(plan, edits)}</p>
        <p className="muted">{plan.invite_draft_id ? 'Both are' : 'It is'} released to the advisor, not to the customer. The agent has no tool that sends anything to a customer or places a trade.</p>
        <details className="decide__doc">
          <summary>Read the plan document as drafted</summary>
          {draft.isPending ? <Loading lines={4} /> : draft.error ? <Note tone="refusal">The document could not be loaded. {draft.error.message}</Note> : <Markdown text={draft.data.body_markdown} />}
          {edited && <p className="muted">This is the document before your edits. The one that is released is written again with them when you approve.</p>}
        </details>
        {plan.invite_draft_id && (
          <details className="decide__doc">
            <summary>Read the meeting invitation draft</summary>
            {invitation.isPending ? (
              <Loading lines={4} />
            ) : invitation.error ? (
              <Note tone="refusal">The meeting invitation draft could not be loaded. {invitation.error.message}</Note>
            ) : (
              <InvitationText text={invitation.data.body_markdown} />
            )}
          </details>
        )}
      </section>

      <section>
        <h3>Your edits</h3>
        {edits.length === 0 ? (
          <p className="muted">None. The plan is approved as the agent drafted it.</p>
        ) : (
          <ul className="decide__list">
            {edits.map((e) => (
              <li key={`${e.recommendation_id}-${e.field}`}>{describeEdit(e, plan.recommendations)}</li>
            ))}
          </ul>
        )}
      </section>

      <section>
        <h3>
          Flagged items you have opened: {flags.length - unopened.length} of {flags.length}
        </h3>
        {flags.length === 0 ? (
          <p className="muted">Nothing on this plan is flagged.</p>
        ) : (
          <ul className="decide__flags">
            {flags.map((f) => {
              const done = isOpened(f, opened)
              return (
                <li key={f.key} className={done ? 'is-done' : ''}>
                  <span className="decide__tick" aria-hidden="true">
                    {done ? '✓' : ''}
                  </span>
                  <span>
                    <span className="decide__kind">{flagKind[f.kind]}</span> {f.label}
                  </span>
                  {done ? (
                    <span className="muted">Opened</span>
                  ) : (
                    <Button small onClick={() => onShowFlag(f.key)}>
                      Show me
                    </Button>
                  )}
                </li>
              )
            })}
          </ul>
        )}
      </section>

      {fullReview && (
        <section>
          <h3>Full review</h3>
          <p className="muted">{plan.lane_reasons.map(tidy).join(' ')} A supervisor approves a plan in full review, after reading the Checks tab and adding a note.</p>
          {needsChecks && (
            <p>
              <Button small onClick={onShowChecks}>
                Open the Checks tab
              </Button>
            </p>
          )}
          <label className="fb-field">
            <span>Approval note</span>
            <textarea className="fb-textarea" rows={2} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why this plan is right for this household" />
          </label>
        </section>
      )}

      {!fullReview && (
        // The server works the lane out again at approval, from the customer's record as it is then.
        // A plan shown here in the fast lane can need a full review by then, and that needs a note.
        <section>
          <h3>Approval note</h3>
          <p className="muted">
            Not needed for a plan in the fast lane. The lane is worked out again when you approve. If the customer’s records have changed and the plan now needs a full review, a supervisor approves it, with a note.
          </p>
          <label className="fb-field">
            <span>Approval note, if one is asked for</span>
            <textarea className="fb-textarea" rows={2} value={note} onChange={(e) => setNote(e.target.value)} placeholder="Why this plan is right for this household" />
          </label>
        </section>
      )}

      {blocked && (
        <Note tone="wait">
          {unopened.length > 0 && `Open ${plural(unopened.length, 'flagged item')} before approving. `}
          {needsChecks && 'Read the Checks tab. '}
          {needsNote && 'Add an approval note.'}
        </Note>
      )}
      {failure && denials.length > 0 && (
        <Note tone="refusal" role="alert">
          <strong>{forbidden ? 'You cannot approve this plan.' : 'The approval was refused by a rule.'}</strong> {failure.message}
          {denials.map((r) => (
            <p key={r.rule_id}>{refusalSentence(r)}</p>
          ))}
          {forbidden && <p>Nothing was released. To approve a plan in full review, choose "Act as the supervisor" at the bottom left.</p>}
        </Note>
      )}
      {failure && denials.length === 0 && (
        <Note tone="refusal" role="alert">
          The approval did not go through. {failure.message}
          {stale && (
            <p>
              <Button small onClick={() => void current.refetch().then(onClose)}>
                Load the plan again
              </Button>
            </p>
          )}
        </Note>
      )}
      {approve.error && !failure && (
        <Note tone="refusal" role="alert">
          The approval did not go through. {approve.error.message}
        </Note>
      )}
    </Dialog>
  )
}

export function RejectDialog({ open, onClose, plan, startedAt }: { open: boolean; onClose: () => void; plan: Plan; startedAt: number }) {
  const reject = useReject(plan.plan_id)
  const [reason, setReason] = useState('')
  const ready = reason.trim().length >= 8
  return (
    <Dialog
      open={open}
      onClose={onClose}
      eyebrow={`${plan.household_name} · version ${plan.version}`}
      title="Reject this plan"
      footer={
        <>
          <Button onClick={onClose}>Back to the plan</Button>
          <Button
            variant="danger"
            disabled={!ready || reject.isPending}
            onClick={() => reject.mutate({ reason: reason.trim(), review_seconds: Math.round((Date.now() - startedAt) / 1000) }, { onSuccess: onClose })}
          >
            {reject.isPending ? 'Rejecting' : 'Reject the plan'}
          </Button>
        </>
      }
    >
      <p>{REJECT_MEANS}</p>
      <label className="fb-field">
        <span>Reason</span>
        <textarea className="fb-textarea" rows={3} value={reason} onChange={(e) => setReason(e.target.value)} placeholder="What is wrong with this plan" />
      </label>
      {!ready && <p className="muted">A reason of a few words is needed.</p>}
      {reject.error && (
        <Note tone="refusal" role="alert">
          The rejection did not go through. {reject.error.message}
        </Note>
      )}
    </Dialog>
  )
}

/** What a rejection does. The plan is not removed: the queue keeps it, with a Rejected tag. */
export const REJECT_MEANS = 'Nothing is released. The reason is recorded in the audit trail with your name. The plan stays in the queue, marked Rejected.'

/** The meeting invitation is a short letter, not Markdown. Its line breaks are kept. */
function InvitationText({ text }: { text: string }) {
  return <div style={{ whiteSpace: 'pre-wrap' }}>{tidy(text)}</div>
}

const DOCUMENT_TITLE: Record<DraftKind, string> = { plan: 'Plan document', meeting_invite: 'Meeting invitation draft' }

/** One of the plan's two drafts, as the drafts gateway holds it now: the plan document or the meeting invitation. */
export function DocumentDialog({ open, onClose, plan, kind = 'plan' }: { open: boolean; onClose: () => void; plan: Plan; kind?: DraftKind }) {
  const draft = usePlanDraft(plan.plan_id, open, kind)
  const title = DOCUMENT_TITLE[kind]
  return (
    <Dialog open={open} onClose={onClose} wide eyebrow={draft.data ? `${draft.data.status === 'released' ? 'Released to the advisor' : 'Draft, not released'} · version ${draft.data.version} · ${draft.data.draft_id}` : title} title={title}>
      {draft.isPending ? (
        <Loading />
      ) : draft.error ? (
        <Note tone="refusal">The document could not be loaded. {draft.error.message}</Note>
      ) : kind === 'meeting_invite' ? (
        <InvitationText text={draft.data.body_markdown} />
      ) : (
        <Markdown text={draft.data.body_markdown} />
      )}
    </Dialog>
  )
}
