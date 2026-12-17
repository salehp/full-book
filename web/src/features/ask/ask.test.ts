import { describe, expect, it } from 'vitest'
import { showFromTheQuestion } from './AskPanel'

describe('the Ask panel when an answer arrives', () => {
  it('keeps the question and the tool look-up note on screen: the exchange is shown from its top, not its end', () => {
    const calls: unknown[] = []
    const exchange = { scrollIntoView: (options?: boolean | ScrollIntoViewOptions) => void calls.push(options) }
    showFromTheQuestion(exchange)
    expect(calls).toEqual([{ block: 'start', behavior: 'smooth' }])
  })

  it('does nothing before there is a question', () => {
    expect(() => showFromTheQuestion(null)).not.toThrow()
  })
})
