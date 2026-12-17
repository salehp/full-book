// The keyboard on the morning queue. The hint on the screen says "J K to move,
// Enter to open", and this is the rule that makes it true:
//
//   1. J and K move the selection. They also take the keyboard to the queue:
//      focus leaves any button or link it was resting on.
//   2. Enter opens the selected plan.
//   3. The one exception: Enter does a button's or a link's own action when Tab
//      put the focus on it, and neither J, K nor the mouse has been used since.
//
// So a click on the sidebar link or on a lane tab does not capture Enter. The
// click leaves focus on that control, but the reader did not tab to it. A
// reader who works by keyboard alone still gets every control: Tab to it, Enter.
// Nothing here applies while the reader is typing, a dialog is open, the Ask
// panel has the focus, or a modifier key is held.

export type QueueKeyAction = 'down' | 'up' | 'open' | null

export interface QueueKey {
  key: string
  /** A modifier is held: Ctrl, Alt or the Command key. */
  modified: boolean
}

export interface QueueKeyContext {
  /** The key was pressed in a text field, a select, or anything else that takes typing. */
  typing: boolean
  /** A dialog is open, or the focus is in the Ask panel. The queue is not what the reader is using. */
  elsewhere: boolean
  /** The focus is on a button or a link. */
  onControl: boolean
  /** Tab put the focus where it is, and J, K and the mouse have not been used since. */
  tabbed: boolean
}

/** What a key press on the morning queue does. */
export function queueKeyAction({ key, modified }: QueueKey, { typing, elsewhere, onControl, tabbed }: QueueKeyContext): QueueKeyAction {
  if (modified || typing || elsewhere) return null
  if (key === 'j' || key === 'J') return 'down'
  if (key === 'k' || key === 'K') return 'up'
  if (key === 'Enter') return onControl && tabbed ? null : 'open'
  return null
}

/** How the focus last moved, which is all rule 3 needs to know. */
export function tabbedAfter(tabbed: boolean, input: { key?: string; pointer?: boolean }): boolean {
  if (input.pointer) return false
  if (input.key === 'Tab') return true
  if (input.key === 'j' || input.key === 'J' || input.key === 'k' || input.key === 'K') return false
  return tabbed
}
