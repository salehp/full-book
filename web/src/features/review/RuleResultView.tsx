import type { Evidence, RuleResult } from '../../api/types'
import { money, tidy } from '../../lib/format'
import { factLabel, factValue, outcomeLabel, words } from '../../lib/labels'

// Shown on their own lines, not in the table of numbers. A proposal's title is shown where the refusal is.
const SEPARATE = new Set(['evidence_refs', 'max_allowed', 'proposal_title'])

interface Props {
  result: RuleResult
  compact?: boolean
  /** When given, the records the rule read are named, not just listed by id. */
  evidence?: Record<string, Evidence>
}

/** One rule result: the verdict, the sentence, and the numbers the rule used. */
export function RuleResultView({ result, compact = false, evidence }: Props) {
  const facts = Object.entries(result.facts ?? {}).filter(([key]) => !SEPARATE.has(key))
  const refs = result.facts?.evidence_refs
  const read = Array.isArray(refs) ? refs.filter((r): r is string => typeof r === 'string') : []
  return (
    <div className={`rule rule--${result.outcome}`}>
      <div className="rule__head">
        <span className="rule__outcome">{outcomeLabel[result.outcome] ?? words(result.outcome)}</span>
        <span className="rule__title">{result.title}</span>
      </div>
      <p className="rule__message">{tidy(result.message)}</p>
      {result.outcome === 'deny' && result.max_allowed != null && (
        <p className="rule__max">
          Most allowed: <strong className="num">{money(result.max_allowed)}</strong>
        </p>
      )}
      {!compact && facts.length > 0 && (
        <dl className="rule__facts">
          {facts.map(([key, value]) => (
            <div key={key}>
              <dt>{factLabel(key)}</dt>
              <dd className="mono">{factValue(key, value)}</dd>
            </div>
          ))}
        </dl>
      )}
      {!compact && read.length > 0 && (
        <p className="rule__read">
          Records the rule read itself:{' '}
          {read.map((ref, i) => (
            <span key={ref}>
              {i > 0 && ', '}
              {evidence?.[ref] ? tidy(evidence[ref].label) : <span className="mono">{ref}</span>}
            </span>
          ))}
        </p>
      )}
      <p className="rule__id mono">
        {result.rule_id} · version {result.rule_version}
      </p>
    </div>
  )
}
