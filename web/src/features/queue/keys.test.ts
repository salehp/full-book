import { describe, expect, it } from 'vitest'
import { queueKeyAction, tabbedAfter, type QueueKeyContext } from './keys'

const onThePage: QueueKeyContext = { typing: false, elsewhere: false, onControl: false, tabbed: false }
const press = (key: string, context: Partial<QueueKeyContext> = {}, modified = false) => queueKeyAction({ key, modified }, { ...onThePage, ...context })

describe('the keyboard on the morning queue', () => {
  it('moves with J and K and opens with Enter', () => {
    expect(press('j')).toBe('down')
    expect(press('k')).toBe('up')
    expect(press('Enter')).toBe('open')
    expect(press('x')).toBeNull()
  })

  it('opens the selected plan with Enter after a click on the sidebar link or a lane tab', () => {
    // The click leaves the focus on the link or the tab. The reader did not tab to it, so Enter is still "open".
    let tabbed = tabbedAfter(false, { pointer: true })
    expect(press('j', { onControl: true, tabbed })).toBe('down')
    tabbed = tabbedAfter(tabbed, { key: 'j' })
    expect(press('Enter', { onControl: true, tabbed })).toBe('open')
    // With no J in between as well.
    expect(press('Enter', { onControl: true, tabbed: tabbedAfter(false, { pointer: true }) })).toBe('open')
  })

  it('leaves Enter to a button or a link the reader tabbed to', () => {
    const tabbed = tabbedAfter(false, { key: 'Tab' })
    expect(tabbed).toBe(true)
    expect(press('Enter', { onControl: true, tabbed })).toBeNull()
    // Tab that lands on no control changes nothing: Enter opens the plan.
    expect(press('Enter', { onControl: false, tabbed })).toBe('open')
  })

  it('takes the keyboard back to the queue on J or K, and forgets the Tab on a click', () => {
    expect(tabbedAfter(true, { key: 'j' })).toBe(false)
    expect(tabbedAfter(true, { key: 'K' })).toBe(false)
    expect(tabbedAfter(true, { pointer: true })).toBe(false)
    expect(tabbedAfter(true, { key: 'Enter' })).toBe(true)
    expect(tabbedAfter(false, { key: 'Enter' })).toBe(false)
  })

  it('does nothing while the reader types, a dialog or the Ask panel has the focus, or a modifier is held', () => {
    for (const key of ['j', 'k', 'Enter']) {
      expect(press(key, { typing: true })).toBeNull()
      expect(press(key, { elsewhere: true })).toBeNull()
      expect(press(key, {}, true)).toBeNull()
    }
  })
})
