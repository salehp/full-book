// The live run: the agent working, drawn from the server-sent event stream.
// A replay of a stored run goes through exactly the same code, and says on
// the screen that it is a replay.

import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useMemo, useRef, useState } from 'react'
import { Link, useParams, useSearchParams } from 'react-router'
import { api } from '../../api/client'
import { useHousehold, useRun } from '../../api/hooks'
import type { AuditEvent } from '../../api/types'
import { AgentLabel, Button, ButtonLink, ErrorState, Eyebrow, LaneTag, Note, Tag } from '../../brand'
import { cost, count, duration, plural, time } from '../../lib/format'
import { actorLabel, actorType, plainArgs, toolLabel } from '../../lib/labels'
import { usePageTitle } from '../../lib/usePageTitle'
import { acceptedTitles, cannotBeApproved, droppedSentences, eventTitle, isRefusal, ruleResultsIn, uncheckedTags } from '../../lib/events'
import { refusedProposal, type Proposal } from '../review/model'
import { RuleResultView } from '../review/RuleResultView'
import { closingCard } from './outcome'

type Phase = 'connecting' | 'streaming' | 'done' | 'error'

const isRecord = (v: unknown): v is Record<string, unknown> => typeof v === 'object' && v !== null && !Array.isArray(v)
const LANES = new Set(['fast', 'full_review', 'data_request', 'hold'])

/**
 * One event of a run. A row that holds text the model wrote before the check
 * step carries a "Not yet checked" tag, and a second tag once the check has
 * dropped the sentence. `dropped` comes from `droppedSentences` over the run,
 * and `accepted` from `acceptedTitles` over the run.
 */
export function Moment({ event, dropped, accepted }: { event: AuditEvent; dropped?: ReadonlySet<string>; accepted?: ReadonlyMap<number, string> }) {
  const p = event.payload
  const unchecked = uncheckedTags(event, dropped).map((tag) => (
    <Tag key={tag.label} tone={tag.tone}>
      {tag.label}
    </Tag>
  ))
  const when = (
    <time className="run-time mono" dateTime={event.ts}>
      {time(event.ts)}
    </time>
  )
  const who = <span className="run-who">{actorLabel(event.actor)}</span>
  const results = ruleResultsIn(p)
  const denial = results.find((r) => r.outcome === 'deny')
  // The same title as on the audit trail: one builder for every screen.
  const title = eventTitle(event, accepted)
  const actor = actorLabel(event.actor)

  switch (event.kind) {
    case 'run.started':
      return (
        <li className="run-item run-item--start">
          {when}
          <p>{title}</p>
        </li>
      )
    case 'step.started':
      return (
        <li className="run-step">
          <h2>{title}</h2>
          {who}
        </li>
      )
    case 'tool.called': {
      const tool = typeof p.tool === 'string' ? p.tool : null
      const given = isRecord(p.arguments) ? p.arguments : isRecord(p.args) ? p.args : null
      const args = given ? plainArgs(given) : ''
      return (
        <li className="run-item run-item--tool">
          {when}
          <p>
            {who} <strong>{tool ? toolLabel(tool) : title}</strong>
            {args && <span className="run-args">: {args}</span>}
            {tool && <span className="run-toolname mono">{tool}</span>} {unchecked}
          </p>
        </li>
      )
    }
    case 'tool.result': {
      const failed = p.ok === false
      const records = Array.isArray(p.evidence_refs) ? p.evidence_refs.length : null
      return (
        <li className={`run-item run-item--result${failed ? ' run-item--dropped' : ''}`}>
          {when}
          <p>
            {failed ? `The tool failed. ${typeof p.error === 'string' ? p.error : ''}` : records == null ? title : records === 0 ? 'Done. No records returned' : `Returned ${plural(records, 'record')}`}
            {event.duration_ms != null && <span className="run-meta mono"> · {duration(event.duration_ms)}</span>}
          </p>
        </li>
      )
    }
    case 'model.called':
      return (
        <li className="run-item run-item--model">
          {when}
          <p>
            <AgentLabel>Model call</AgentLabel> {title}
            {(event.tokens_in != null || event.cost_usd != null) && (
              <span className="run-meta mono">
                {' '}
                {count(event.tokens_in ?? 0)} tokens in, {count(event.tokens_out ?? 0)} out{event.cost_usd != null && ` · ${cost(event.cost_usd)}`}
              </span>
            )}
          </p>
        </li>
      )
    case 'recommendation.proposed':
      return (
        <li className="run-item run-item--proposed">
          {when}
          <p>
            {who} <strong>{title}</strong>
          </p>
        </li>
      )
    // Every refusal is drawn the same way, and the "Policy refusals" figure counts exactly these rows.
    case 'recommendation.denied':
    case 'tool.denied':
    case 'edit.denied':
    case 'approval.denied':
    case 'model.denied':
      return (
        <li className="run-refusal">
          <Eyebrow>
            {denial ? 'Refused by policy' : 'Refused'} · {time(event.ts)} {unchecked}
          </Eyebrow>
          <p className="run-refusal__sentence">{title}</p>
          {denial && event.kind === 'recommendation.denied' && (
            <p className="run-refusal__what">
              The proposal was <s>{refusedProposal(denial, isRecord(p.proposal) ? (p.proposal as Proposal) : null)}</s>. The agent cannot skip a rule. It has to change the plan.
            </p>
          )}
          {denial && <RuleResultView result={denial} />}
        </li>
      )
    case 'recommendation.accepted':
      return (
        <li className="run-pass">
          {when}
          <p>
            <strong>{title}</strong>
            {results.length > 0 && <span className="run-meta"> Passed {plural(results.filter((r) => r.outcome !== 'deny').length, 'check')}</span>}
          </p>
        </li>
      )
    case 'statement.dropped':
      return (
        <li className="run-item run-item--dropped">
          {when}
          <p>
            {who} {title}
          </p>
        </li>
      )
    case 'checker.verdict':
      return (
        <li className="run-pass run-pass--checker">
          {when}
          <p>
            <strong>{title}</strong>
          </p>
        </li>
      )
    case 'plan.routed':
      return (
        <li className="run-item run-item--routed">
          {when}
          <p>
            {typeof p.lane === 'string' && LANES.has(p.lane) && <LaneTag lane={p.lane as 'fast'} />} {title}
          </p>
        </li>
      )
    case 'approval.requested':
      return (
        <li className="run-wait">
          <Eyebrow>
            {cannotBeApproved(p) ? 'Handed to the advisor' : 'Paused for a person'} · {time(event.ts)}
          </Eyebrow>
          <p>{title}</p>
        </li>
      )
    default:
      return (
        <li className={`run-item${event.kind === 'run.failed' ? ' run-item--dropped' : ''}`}>
          {when}
          <p>
            {/* A title that starts with the person's name does not need the name twice. */}
            {!title.startsWith(actor) && who} {title} {unchecked}
          </p>
        </li>
      )
  }
}

function Stream({ runId, replay }: { runId: string; replay: boolean }) {
  const run = useRun(runId)
  const client = useQueryClient()
  const householdId = run.data?.household_id ?? ''
  const household = useHousehold(householdId)
  const [events, setEvents] = useState<AuditEvent[]>([])
  const [phase, setPhase] = useState<Phase>('connecting')
  const [problem, setProblem] = useState<string | null>(null)
  const end = useRef<HTMLDivElement>(null)
  const refetchRun = run.refetch

  useEffect(() => {
    const seen = new Set<number>()
    const close = api.runEvents(runId, replay, {
      onEvent: (event) => {
        if (seen.has(event.event_id)) return
        seen.add(event.event_id)
        setPhase('streaming')
        setEvents((list) => [...list, event])
      },
      onDone: () => {
        setPhase('done')
        void refetchRun()
        for (const queryKey of [['queue'], ['metrics'], ['insights'], ['audit']]) void client.invalidateQueries({ queryKey })
      },
      onError: (message) => {
        setProblem(message)
        setPhase('error')
      },
    })
    return close
  }, [runId, replay, client, refetchRun])

  // Follow the run while the reader stays at the bottom. Scrolling up stops it.
  const follow = useRef(true)
  useEffect(() => {
    const main = document.getElementById('main')
    if (!main) return
    const onScroll = () => {
      follow.current = main.scrollHeight - main.scrollTop - main.clientHeight < 160
    }
    main.addEventListener('scroll', onScroll, { passive: true })
    return () => main.removeEventListener('scroll', onScroll)
  }, [])
  useEffect(() => {
    if (follow.current) end.current?.scrollIntoView({ block: 'end' })
  }, [events.length, phase])

  const name = household.data?.profile.name ?? (householdId || 'Plan run')
  usePageTitle(`${replay ? 'Replay' : 'Live run'}: ${name}`)

  const stats = useMemo(() => {
    const first = events[0]
    // The agent's own time: up to the point it hands the plan to a person. Opening or approving the plan later does not count.
    const last = events.findLast((e) => e.kind === 'approval.requested') ?? events.findLast((e) => actorType(e.actor) !== 'person')
    return {
      tools: events.filter((e) => e.kind === 'tool.called').length,
      refusals: events.filter(isRefusal).length,
      dropped: events.filter((e) => e.kind === 'statement.dropped').length,
      elapsed: first && last ? new Date(last.ts).getTime() - new Date(first.ts).getTime() : 0,
      tokens: events.reduce((sum, e) => sum + (e.tokens_in ?? 0) + (e.tokens_out ?? 0), 0),
      spend: events.reduce((sum, e) => sum + (e.cost_usd ?? 0), 0),
    }
  }, [events])

  // A sentence the check dropped is tagged on the earlier rows that carried it, as soon as the drop arrives.
  const dropped = useMemo(() => droppedSentences(events), [events])
  // A proposal carries the title the policy accepted it under, as soon as that row arrives.
  const accepted = useMemo(() => acceptedTitles(events), [events])

  const planId = run.data?.plan_id ?? events.findLast((e) => e.plan_id)?.plan_id ?? null
  const scripted = run.data?.mode === 'scripted'
  // The closing card follows from the events on screen: released, rejected, ready in a lane, a data request, or on hold.
  const closing = useMemo(() => closingCard(events, run.data?.status === 'failed'), [events, run.data?.status])

  if (run.error) {
    return (
      <div className="page">
        <ErrorState error={run.error} what="this run" onRetry={() => void run.refetch()} />
        <ButtonLink to="/">Back to the morning queue</ButtonLink>
      </div>
    )
  }

  return (
    <div className="page page--run">
      <p className="crumbs">
        <Link to="/">Morning queue</Link> <span aria-hidden="true">/</span> {replay ? 'Replay of a stored run' : 'Live run'}
      </p>
      <div className="run">
        <section className="run__main" aria-label={replay ? 'What the agent did' : 'What the agent is doing'}>
          <header className="run__head">
            <Eyebrow>
              {replay ? 'Replay' : 'Live run'} · <span className="mono">{runId}</span>
            </Eyebrow>
            <h1>{name}</h1>
            <p className="muted">
              {replay
                ? 'This is a replay. These are the stored audit events of the run, shown again one at a time in the order they were written.'
                : 'Every line below is an audit event of this run. They are shown one at a time, so they can be read. That can take longer than the run itself.'}
              {scripted && ` The scripted model ${replay ? 'drove' : 'drives'} this run. It uses the same tools and the same policy rules as a language model.`}
            </p>
          </header>

          {phase === 'connecting' && (
            <p className="run-connecting" role="status">
              <AgentLabel>Connecting to the run</AgentLabel>
            </p>
          )}
          <ol className="run-log" role="log" aria-live="polite" aria-label="Run events">
            {events.map((e) => (
              <Moment key={e.event_id} event={e} dropped={dropped} accepted={accepted} />
            ))}
          </ol>
          {phase === 'streaming' && (
            <p className="run-working" role="status">
              <span className="run-pulse" aria-hidden="true" /> {replay ? 'Replaying the stored run' : 'The agent is working'}
            </p>
          )}
          {phase === 'error' && (
            <Note tone="refusal" role="alert">
              {problem} {events.length > 0 && 'The events above were received before it stopped.'}
            </Note>
          )}
          {phase === 'done' && (
            <div className="run-done">
              {replay && <Eyebrow>End of the replay</Eyebrow>}
              <h2>{closing.title}</h2>
              <p>{closing.body}</p>
              {planId && (
                <ButtonLink to={`/plans/${planId}`} variant="primary">
                  Open the plan
                </ButtonLink>
              )}
            </div>
          )}
          <div ref={end} />
        </section>

        <aside className="run__side" aria-label="Run summary">
          <Eyebrow>{phase === 'error' ? 'Stopped' : replay ? (phase === 'done' ? 'Replay finished' : 'Replaying') : phase === 'done' ? 'Finished' : 'In progress'}</Eyebrow>
          <dl className="run-stats">
            <div>
              <dt>Events</dt>
              <dd className="num">{events.length}</dd>
            </div>
            <div>
              <dt>Tool calls</dt>
              <dd className="num">{stats.tools}</dd>
            </div>
            <div className={stats.refusals ? 'is-refusal' : ''}>
              <dt>Policy refusals</dt>
              <dd className="num">{stats.refusals}</dd>
            </div>
            <div>
              <dt>Statements dropped</dt>
              <dd className="num">{stats.dropped}</dd>
            </div>
            <div>
              <dt>Time the agent took</dt>
              <dd className="num">{duration(stats.elapsed) || '0 ms'}</dd>
            </div>
            <div>
              <dt>Model</dt>
              <dd>{run.data ? (scripted ? 'Scripted, no tokens' : stats.tokens ? `${count(stats.tokens)} tokens, ${cost(stats.spend)}` : 'Language model') : ''}</dd>
            </div>
          </dl>
          {planId && phase === 'done' && (
            <ButtonLink to={`/plans/${planId}`} variant="primary">
              Open the plan
            </ButtonLink>
          )}
          {householdId && <ButtonLink to={`/households/${householdId}`}>Open the household</ButtonLink>}
          <p className="muted">The agent cannot trade, send anything to a customer or refuse a customer anything. No such tool exists.</p>
        </aside>
      </div>
    </div>
  )
}

export function RunPage() {
  const { runId = '' } = useParams()
  const [params] = useSearchParams()
  const replay = params.get('replay') === '1'
  const [round, setRound] = useState(0)
  return (
    <>
      <Stream key={`${runId}-${replay}-${round}`} runId={runId} replay={replay} />
      {replay && (
        <div className="run-again">
          <Button small onClick={() => setRound((r) => r + 1)}>
            Replay from the start
          </Button>
        </div>
      )}
    </>
  )
}
