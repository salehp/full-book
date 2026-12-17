// A small renderer for the Markdown the backend sends: headings, paragraphs,
// lists, simple tables, bold, and numbered citation marks. Nothing else is needed, so there
// is no Markdown library.

import type { ReactNode } from 'react'
import { splitCitations } from './citations'
import { tidy } from './format'

interface Props {
  text: string
  /** How many sources the text may cite. Marks above this stay as plain text. */
  citations?: number
  renderCite?: (number: number, key: string) => ReactNode
}

type Block = { type: 'h1' | 'h2' | 'p'; text: string } | { type: 'ul' | 'ol'; items: string[] } | { type: 'table'; rows: string[][] }

/** The cells of a table line such as "| Line | Amount |". */
const cells = (line: string) => line.replace(/^\||\|$/g, '').split('|').map((cell) => cell.trim())

function blocks(text: string): Block[] {
  const out: Block[] = []
  let para: string[] = []
  const flush = () => {
    if (para.length) out.push({ type: 'p', text: para.join(' ') })
    para = []
  }
  for (const raw of text.split('\n')) {
    const line = raw.trim()
    const bullet = /^[-*]\s+(.*)$/.exec(line)
    const numbered = /^\d+\.\s+(.*)$/.exec(line)
    const last = out.at(-1)
    if (!line) flush()
    else if (line.startsWith('|')) {
      flush()
      // The line of dashes under the header only marks the header. It is not a row.
      if (/^[|\s:-]+$/.test(line)) continue
      if (last?.type === 'table') last.rows.push(cells(line))
      else out.push({ type: 'table', rows: [cells(line)] })
    } else if (line.startsWith('## ')) {
      flush()
      out.push({ type: 'h2', text: line.slice(3) })
    } else if (line.startsWith('# ')) {
      flush()
      out.push({ type: 'h1', text: line.slice(2) })
    } else if (bullet) {
      flush()
      // A bullet straight under a numbered item belongs to that item.
      if (last?.type === 'ol' && raw.startsWith(' ')) last.items[last.items.length - 1] += `\n${bullet[1]}`
      else if (last?.type === 'ul') last.items.push(bullet[1]!)
      else out.push({ type: 'ul', items: [bullet[1]!] })
    } else if (numbered) {
      flush()
      if (last?.type === 'ol') last.items.push(numbered[1]!)
      else out.push({ type: 'ol', items: [numbered[1]!] })
    } else para.push(line)
  }
  flush()
  return out
}

export function Markdown({ text, citations = 0, renderCite }: Props) {
  const inline = (source: string, key: string): ReactNode[] =>
    source.split(/(\*\*[^*]+\*\*)/g).flatMap((piece, i) => {
      if (piece.startsWith('**') && piece.endsWith('**')) return [<strong key={`${key}-b${i}`}>{piece.slice(2, -2)}</strong>]
      return splitCitations(piece, renderCite ? citations : 0).map((part, j) =>
        part.type === 'cite' ? renderCite!(part.number, `${key}-c${i}-${j}`) : <span key={`${key}-t${i}-${j}`}>{part.text}</span>,
      )
    })
  const item = (source: string, key: string): ReactNode => {
    const [head, ...rest] = source.split('\n')
    return (
      <li key={key}>
        {inline(head ?? '', key)}
        {rest.length > 0 && <ul>{rest.map((r, i) => <li key={i}>{inline(r, `${key}-s${i}`)}</li>)}</ul>}
      </li>
    )
  }
  return (
    <div className="md">
      {blocks(tidy(text)).map((b, i) => {
        const key = `b${i}`
        if (b.type === 'h1') return <h2 key={key}>{inline(b.text, key)}</h2>
        if (b.type === 'h2') return <h3 key={key}>{inline(b.text, key)}</h3>
        if (b.type === 'p') return <p key={key}>{inline(b.text, key)}</p>
        if (b.type === 'table') {
          const [head, ...body] = b.rows
          return (
            <table key={key}>
              <thead>
                <tr>{head?.map((cell, j) => <th key={j} scope="col">{inline(cell, `${key}-h${j}`)}</th>)}</tr>
              </thead>
              <tbody>
                {body.map((row, r) => (
                  <tr key={r}>{row.map((cell, j) => <td key={j}>{inline(cell, `${key}-${r}-${j}`)}</td>)}</tr>
                ))}
              </tbody>
            </table>
          )
        }
        if (b.type !== 'ul' && b.type !== 'ol') return null
        const List = b.type
        return <List key={key}>{b.items.map((x, j) => item(x, `${key}-${j}`))}</List>
      })}
    </div>
  )
}
