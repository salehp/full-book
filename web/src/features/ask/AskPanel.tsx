// The Ask panel. One keystroke away on every screen, already aware of the
// household or plan on screen. Answers cite their records by number, and a
// number opens the record.

import { useEffect, useRef, useState, type FormEvent } from 'react'
import { useAsk as useAskMutation, useAskSuggestions } from '../../api/hooks'
import type { AskAnswer, Evidence } from '../../api/types'
import { AgentLabel, Button, Cite, CloseIcon, Kbd, Note } from '../../brand'
import { date, plural, tidy } from '../../lib/format'
import { Markdown } from '../../lib/markdown'
import { toolLabel, toolList, words } from '../../lib/labels'
import { useAsk } from './AskContext'

interface Exchange {
  id: number
  question: string
  answer?: AskAnswer
  error?: string
}

const BOOK_FALLBACK = ['Which deposits mature in the next 60 days?', 'Where is money leaving for outside firms?', 'Which plans did the agent have to re-plan?']
const HOUSEHOLD_FALLBACK = ['Why this amount and not more?', 'What should I confirm with the customer first?', 'Which rules did this plan have to pass?']

function Source({ n, evidence, open, onToggle }: { n: number; evidence: Evidence; open: boolean; onToggle: () => void }) {
  return (
    <li className={`ask-source${open ? ' is-open' : ''}`}>
      <button type="button" onClick={onToggle} aria-expanded={open}>
        <span className="fb-cite" aria-hidden="true">
          {n}
        </span>
        <span>
          {tidy(evidence.label)}
          {!open && <small>{tidy(evidence.value)}</small>}
        </span>
      </button>
      {open && (
        <dl>
          <div>
            <dt>Value</dt>
            <dd>{tidy(evidence.value)}</dd>
          </div>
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
      )}
    </li>
  )
}

/**
 * Bring the newest exchange to the top of the panel. The question, and the
 * note that the agent looked up a tool, sit at the top of an exchange, so they
 * stay on screen when a long answer arrives. Scrolling to the end of the
 * thread would push them out of view.
 */
export function showFromTheQuestion(exchange: Pick<HTMLElement, 'scrollIntoView'> | null): void {
  exchange?.scrollIntoView({ block: 'start', behavior: 'smooth' })
}

function Answer({ exchange }: { exchange: Exchange }) {
  const [openSource, setOpenSource] = useState<number | null>(null)
  const { answer } = exchange
  if (exchange.error) return <Note tone="refusal" role="alert">{exchange.error}</Note>
  if (!answer) {
    return (
      <p className="ask-thinking" role="status">
        <AgentLabel>Reading the records</AgentLabel>
      </p>
    )
  }
  return (
    <div className="ask-answer">
      <AgentLabel>{answer.model.scripted ? 'Agent, scripted model' : 'Agent'}</AgentLabel>
      {answer.tools_found.length > 0 && (
        <p className="ask-lookup" data-testid="ask-lookup">
          <strong>Looked up a tool.</strong> The agent did not start with a tool for this, so it searched the catalogue and found: {toolList(answer.tools_found)}. It may only find read tools inside its own scope.
        </p>
      )}
      <Markdown
        text={answer.answer_markdown}
        citations={answer.citations.length}
        renderCite={(n, key) => (
          <Cite key={key} number={n} label={tidy(answer.citations[n - 1]?.label ?? '')} pressed={openSource === n} onClick={() => setOpenSource(openSource === n ? null : n)} />
        )}
      />
      {answer.citations.length > 0 ? (
        <ol className="ask-sources" aria-label="Records cited">
          {answer.citations.map((e, i) => (
            <Source key={e.ref} n={i + 1} evidence={e} open={openSource === i + 1} onToggle={() => setOpenSource(openSource === i + 1 ? null : i + 1)} />
          ))}
        </ol>
      ) : (
        <p className="ask-nosource">This answer cites no records.</p>
      )}
      {answer.tools_used.length > 0 && (
        <details className="ask-steps">
          <summary>What the agent did: {plural(answer.tools_used.length, 'tool call')}</summary>
          <ol>
            {answer.tools_used.map((tool, i) => (
              <li key={`${tool}-${i}`}>
                {toolLabel(tool)} <span className="mono muted">{tool}</span>
              </li>
            ))}
          </ol>
          <p className="muted">From the audit trail of this question, not from the model.</p>
        </details>
      )}
    </div>
  )
}

export function AskPanel() {
  const { open, setOpen, scope, queued, takeQueued } = useAsk()
  const [thread, setThread] = useState<Exchange[]>([])
  const [text, setText] = useState('')
  const input = useRef<HTMLInputElement>(null)
  const latest = useRef<HTMLLIElement>(null)
  const nextId = useRef(1)
  const ask = useAskMutation()
  const suggestions = useAskSuggestions(scope.householdId, scope.planId, open)
  const scopeKey = `${scope.householdId}|${scope.planId}`
  const pending = thread.some((x) => !x.answer && !x.error)

  // A different household or plan starts a fresh conversation.
  const [threadScope, setThreadScope] = useState(scopeKey)
  if (threadScope !== scopeKey) {
    setThreadScope(scopeKey)
    setThread([])
  }

  const send = (question: string) => {
    const q = question.trim()
    if (!q || pending) return
    const id = nextId.current++
    const threadId = thread.findLast((x) => x.answer)?.answer?.thread_id ?? null
    setThread((t) => [...t, { id, question: q }])
    setText('')
    ask.mutate(
      { question: q, household_id: scope.householdId, plan_id: scope.planId, thread_id: threadId },
      {
        onSuccess: (answer) => setThread((t) => t.map((x) => (x.id === id ? { ...x, answer } : x))),
        onError: (error) => setThread((t) => t.map((x) => (x.id === id ? { ...x, error: error.message } : x))),
      },
    )
  }

  useEffect(() => {
    if (open) input.current?.focus()
  }, [open])

  useEffect(() => {
    if (open && queued) {
      send(queued)
      takeQueued()
    }
    // `send` reads the latest thread. Only a new queued question should trigger this.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, queued])

  // When a question is asked, and again when its answer arrives.
  useEffect(() => {
    showFromTheQuestion(latest.current)
  }, [thread])

  const onSubmit = (e: FormEvent) => {
    e.preventDefault()
    send(text)
  }

  const chips = suggestions.data?.length ? suggestions.data : scope.householdId || scope.planId ? HOUSEHOLD_FALLBACK : BOOK_FALLBACK
  const last = thread.at(-1)
  const followUps = last?.answer?.follow_ups ?? []

  return (
    <aside id="ask-panel" className="ask" aria-label="Ask the agent" hidden={!open}>
      <header className="ask__head">
        <div>
          <AgentLabel>Ask</AgentLabel>
          <h2>{scope.label ?? 'The whole book'}</h2>
          <p>{scope.label ? 'Answers use this household’s records and its plan.' : 'Answers use every household the agent can read.'}</p>
        </div>
        <button type="button" className="fb-iconbtn" onClick={() => setOpen(false)} aria-label="Close the Ask panel">
          <CloseIcon />
        </button>
      </header>

      <div className="ask__body">
        {thread.length === 0 ? (
          <div className="ask__start">
            <p>The agent reads the same records you see, and nothing else. It cannot change anything. Every fact in an answer carries a number that opens its record.</p>
            <p className="fb-eyebrow">Suggested</p>
            <ul className="ask-chips">
              {chips.map((q) => (
                <li key={q}>
                  <button type="button" onClick={() => send(q)}>
                    {q}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        ) : (
          <ol className="ask-thread">
            {thread.map((x, i) => (
              <li key={x.id} ref={i === thread.length - 1 ? latest : undefined}>
                <h3>{x.question}</h3>
                <Answer exchange={x} />
              </li>
            ))}
          </ol>
        )}
        {followUps.length > 0 && (
          <div className="ask__follow">
            <p className="fb-eyebrow">Follow up</p>
            <ul className="ask-chips">
              {followUps.map((q) => (
                <li key={q}>
                  <button type="button" onClick={() => send(q)}>
                    {q}
                  </button>
                </li>
              ))}
            </ul>
          </div>
        )}
      </div>

      <form className="ask__form" onSubmit={onSubmit}>
        <label className="sr-only" htmlFor="ask-input">
          Your question
        </label>
        <input
          id="ask-input"
          ref={input}
          className="fb-input"
          value={text}
          onChange={(e) => setText(e.target.value)}
          placeholder={scope.label ? 'Ask about this household' : 'Ask about the book'}
          autoComplete="off"
        />
        <Button type="submit" variant="primary" disabled={!text.trim() || pending}>
          Ask
        </Button>
        <p className="ask__hint">
          <Kbd>Esc</Kbd> closes. Read-only: the Ask agent has no write tools.
        </p>
      </form>
    </aside>
  )
}
