import { Link } from 'react-router'
import type { AuditEvent } from '../../api/types'
import { Tag } from '../../brand'
import { eventTitle, eventTool, uncheckedTags } from '../../lib/events'
import { cost, count, duration, time } from '../../lib/format'
import { actorLabel, actorType, eventKindLabel } from '../../lib/labels'

const REFUSALS = new Set(['recommendation.denied', 'tool.denied', 'edit.denied', 'run.failed', 'statement.dropped'])

/**
 * One line of the audit trail: when, who, what, and what it cost.
 * `dropped` is the set of sentences the check step dropped, from
 * `droppedSentences` over the list this row is in. A row that holds text the
 * model wrote before the check is tagged, so it never reads as a checked fact.
 */
export function EventRow({ event, showHousehold = false, dropped }: { event: AuditEvent; showHousehold?: boolean; dropped?: ReadonlySet<string> }) {
  const type = actorType(event.actor)
  const tokens = event.tokens_in != null || event.tokens_out != null
  const tool = eventTool(event)
  const tags = uncheckedTags(event, dropped)
  return (
    <li className={`event event--${type}${REFUSALS.has(event.kind) ? ' event--refusal' : ''}`}>
      <time className="event__time mono" dateTime={event.ts}>
        {time(event.ts)}
      </time>
      <span className="event__dot" aria-hidden="true" />
      <div className="event__body">
        <p className="event__who">
          <strong>{actorLabel(event.actor)}</strong>
          <span>{eventKindLabel(event.kind)}</span>
          {tags.map((tag) => (
            <Tag key={tag.label} tone={tag.tone}>
              {tag.label}
            </Tag>
          ))}
        </p>
        <p className="event__title">{eventTitle(event)}</p>
        <p className="event__meta mono">
          {showHousehold && event.household_id && (
            <Link to={event.plan_id ? `/plans/${event.plan_id}` : `/households/${event.household_id}`}>{event.household_id}</Link>
          )}
          {tool && <span>{tool}</span>}
          {event.duration_ms != null && <span>{duration(event.duration_ms)}</span>}
          {tokens && (
            <span>
              {count(event.tokens_in ?? 0)} tokens in, {count(event.tokens_out ?? 0)} out
            </span>
          )}
          {event.cost_usd != null && <span>{cost(event.cost_usd)}</span>}
          <span className="event__id">event {event.event_id}</span>
        </p>
      </div>
    </li>
  )
}
