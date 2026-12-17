import type { ReactNode } from 'react'
import type { Evidence, Statement } from '../../api/types'
import { Cite, Tag } from '../../brand'
import type { CitationIndex } from '../../lib/citations'
import { tidy } from '../../lib/format'
import type { Selection } from './model'

interface Props {
  statement: Statement
  index: CitationIndex
  evidence: Record<string, Evidence>
  selection: Selection | null
  onSelect: (selection: Selection) => void
  opened?: boolean
  as?: 'p' | 'li'
}

/**
 * The clickable text of a sentence. It is a span with a button role, not a
 * button element, so a long sentence wraps like text and its citation marks
 * stay on the same line as its last word.
 */
export function SentenceButton({ pressed, onPress, children }: { pressed: boolean; onPress: () => void; children: ReactNode }) {
  return (
    <span
      role="button"
      tabIndex={0}
      className="stmt__text"
      aria-pressed={pressed}
      onClick={onPress}
      onKeyDown={(e) => {
        if (e.key === 'Enter' || e.key === ' ') {
          e.preventDefault()
          onPress()
        }
      }}
    >
      {children}
    </span>
  )
}

/** One sentence of the plan with its numbered citation marks. */
export function StatementLine({ statement, index, evidence, selection, onSelect, opened, as: As = 'p' }: Props) {
  const key = `s:${statement.statement_id}`
  const selected = selection?.key === key
  const text = tidy(statement.text)
  const base = { key, quote: text, refs: statement.refs }
  return (
    <As id={key} className={`stmt${selected ? ' is-selected' : ''}${statement.inferred ? ' stmt--inferred' : ''}${opened ? ' is-opened' : ''}`}>
      <SentenceButton pressed={selected} onPress={() => onSelect(base)}>
        {text}
      </SentenceButton>
      {statement.refs.map((ref) => {
        const n = index.numberOf(ref)
        if (n == null) return null
        return <Cite key={ref} number={n} label={tidy(evidence[ref]?.label ?? 'Record')} pressed={selected && selection?.focus === ref} onClick={() => onSelect({ ...base, focus: ref })} />
      })}
      {statement.inferred && (
        <>
          {' '}
          <Tag tone="brass" plain>
            Inferred, confirm with the customer
          </Tag>
        </>
      )}
    </As>
  )
}
