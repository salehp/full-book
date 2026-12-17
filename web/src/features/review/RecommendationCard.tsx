// One recommendation: what, how much, where, why, the checks it passed, the
// proposals that were refused before it, and the advisor's edit form.

import { useMemo } from 'react'
import { useParams } from 'react-router'
import { usePlanAudit } from '../../api/hooks'
import type { EditValidationResponse, Evidence, Recommendation } from '../../api/types'
import { Button, Eyebrow, Note } from '../../brand'
import type { CitationIndex } from '../../lib/citations'
import { money, plural, tidy } from '../../lib/format'
import { actorLabel, recommendationKindLabel, refusalSentence } from '../../lib/labels'
import { SHELF, portfolioName } from '../../lib/shelf'
import { refusedProposal, refusedProposals, type Draft, type Selection } from './model'
import { StatementLine } from './StatementLine'

interface Props {
  number: number
  rec: Recommendation
  index: CitationIndex
  evidence: Record<string, Evidence>
  selection: Selection | null
  onSelect: (selection: Selection) => void
  opened: Set<string>
  onOpenRefusal: (key: string) => void
  onShowChecks: () => void
  editable: boolean
  editing: boolean
  onEditing: (editing: boolean) => void
  draft: Draft | undefined
  onDraft: (draft: Draft | undefined) => void
  validation: { pending: boolean; response: EditValidationResponse | null; error: string | null }
}

export function RecommendationCard(props: Props) {
  const { number, rec, index, evidence, selection, onSelect, opened, onOpenRefusal, onShowChecks, editable, editing, onEditing, draft, onDraft, validation } = props
  const removed = draft?.remove ?? false
  const amount = draft?.amount ?? rec.amount
  const portfolioId = draft?.portfolio_id ?? rec.portfolio_id
  const changed = draft != null && (removed || (draft.amount != null && draft.amount !== rec.amount) || (draft.portfolio_id != null && draft.portfolio_id !== rec.portfolio_id))
  const passed = rec.rule_results.filter((r) => r.outcome !== 'deny').length
  const review = rec.rule_results.some((r) => r.outcome === 'review')
  const denial = changed && !removed ? validation.response?.results.find((r) => r.outcome === 'deny') : undefined
  const canEditAmount = rec.amount != null
  const canEditPortfolio = rec.portfolio_id != null

  // A plan keeps the rule result of each refusal. What the refused proposal was
  // is in the plan's audit trail, so its full title is read from there.
  const { planId = '' } = useParams()
  const audit = usePlanAudit(planId, planId !== '' && rec.denied_attempts.length > 0)
  const proposalOf = useMemo(() => refusedProposals(audit.data ?? []), [audit.data])

  const setAmount = (raw: string) => {
    const digits = raw.replace(/[^0-9]/g, '')
    onDraft({ ...draft, amount: digits === '' ? 0 : Number(digits) })
  }

  return (
    <li id={`rec-${rec.recommendation_id}`} className={`rec${removed ? ' rec--removed' : ''}`}>
      <div className="rec__num" aria-hidden="true">
        {number}
      </div>
      <div className="rec__main">
        <Eyebrow>{recommendationKindLabel[rec.kind]}</Eyebrow>
        <h3 className="rec__title">{tidy(rec.title)}</h3>

        {(rec.amount != null || rec.portfolio_id) && (
          <dl className="rec__figures">
            {rec.amount != null && (
              <div>
                <dt>Amount</dt>
                <dd className={`rec__amount num${changed && draft?.amount != null && draft.amount !== rec.amount ? ' is-changed' : ''}`}>
                  {changed && draft?.amount != null && draft.amount !== rec.amount && <s>{money(rec.amount)}</s>} {money(amount)}
                </dd>
              </div>
            )}
            {rec.portfolio_id && (
              <div>
                <dt>Portfolio</dt>
                <dd>
                  {changed && draft?.portfolio_id != null && draft.portfolio_id !== rec.portfolio_id && <s>{rec.portfolio_name}</s>}{' '}
                  {portfolioId === rec.portfolio_id ? (rec.portfolio_name ?? portfolioName(portfolioId)) : portfolioName(portfolioId)} <span className="mono muted">{portfolioId}</span>
                </dd>
              </div>
            )}
          </dl>
        )}

        {rec.denied_attempts.length > 0 && (
          <ol className="rec__history" aria-label="Earlier proposals the policy refused">
            {rec.denied_attempts.map((d, i) => {
              const key = `d:${rec.recommendation_id}:${i}`
              return (
                <li key={key} id={key} className={opened.has(key) ? 'is-opened' : ''}>
                  <button type="button" onClick={() => onOpenRefusal(key)}>
                    <span className="rec__struck">
                      <s>{refusedProposal(d, proposalOf(d))}</s>
                    </span>
                    <span className="rec__refusal">{refusalSentence(d)}</span>
                    <span className="rec__see">See the numbers</span>
                  </button>
                </li>
              )
            })}
          </ol>
        )}

        <div className="rec__why">
          {rec.rationale.map((s) => (
            <StatementLine key={s.statement_id} statement={s} index={index} evidence={evidence} selection={selection} onSelect={onSelect} opened={opened.has(`s:${s.statement_id}`)} />
          ))}
        </div>

        <p className="rec__checks">
          <button type="button" className="rec__checks-link" onClick={onShowChecks}>
            {passed === 0 ? 'No rule applies to this recommendation' : `Passed ${plural(passed, 'check')}`}
            {rec.denied_attempts.length > 0 && (passed === 0 ? `. Chosen after ${plural(rec.denied_attempts.length, 'refusal')}` : ` after ${plural(rec.denied_attempts.length, 'refusal')}`)}
            {review && '. Full review required'}
          </button>
          {rec.edited_by && <span className="rec__edited">Edited by {actorLabel(`user:${rec.edited_by}`)}</span>}
        </p>

        {editable && !editing && !changed && (
          <Button small onClick={() => onEditing(true)}>
            Edit this recommendation
          </Button>
        )}

        {editable && (editing || changed) && (
          <div className="rec__edit">
            <Eyebrow>Your edit</Eyebrow>
            {removed ? (
              <Note tone="wait">This recommendation will be removed from the plan when you approve.</Note>
            ) : (
              <div className="rec__fields">
                {canEditAmount && (
                  <label className="fb-field">
                    <span>Amount in dollars</span>
                    <input className="fb-input num" inputMode="numeric" value={amount != null ? amount.toLocaleString('en-US') : ''} onChange={(e) => setAmount(e.target.value)} aria-describedby={`edit-result-${rec.recommendation_id}`} />
                  </label>
                )}
                {canEditPortfolio && (
                  <label className="fb-field">
                    <span>Portfolio</span>
                    <select className="fb-select" value={portfolioId ?? ''} onChange={(e) => onDraft({ ...draft, portfolio_id: e.target.value })}>
                      {SHELF.map((p) => (
                        <option key={p.portfolio_id} value={p.portfolio_id}>
                          {p.name} ({p.note})
                        </option>
                      ))}
                    </select>
                  </label>
                )}
              </div>
            )}

            <div id={`edit-result-${rec.recommendation_id}`} aria-live="polite">
              {changed && !removed && validation.pending && <p className="rec__checking">Checking the edit against policy.</p>}
              {changed && !removed && !validation.pending && validation.error && <Note tone="refusal">The edit could not be checked. {validation.error}</Note>}
              {denial && !validation.pending && (
                <Note tone="refusal" role="alert">
                  <strong>{refusalSentence(denial)}</strong>
                  {denial.max_allowed != null && canEditAmount && (
                    <p className="rec__fix">
                      <Button small onClick={() => onDraft({ ...draft, amount: denial.max_allowed ?? undefined })}>
                        Use {money(denial.max_allowed)}
                      </Button>
                    </p>
                  )}
                </Note>
              )}
              {changed && !removed && !validation.pending && validation.response?.allowed && (
                <Note tone="pass">
                  The edit passes every rule.
                  {validation.response.results.some((r) => r.outcome === 'review') && ' It needs a full review: ' + validation.response.results.find((r) => r.outcome === 'review')!.message}
                </Note>
              )}
            </div>

            <div className="rec__edit-actions">
              {!removed && (
                <Button small variant="danger" onClick={() => onDraft({ remove: true })}>
                  Remove this recommendation
                </Button>
              )}
              <Button
                small
                variant="quiet"
                onClick={() => {
                  onDraft(undefined)
                  onEditing(false)
                }}
              >
                {changed ? 'Undo the edit' : 'Cancel'}
              </Button>
            </div>
          </div>
        )}
      </div>
    </li>
  )
}
