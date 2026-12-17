// Shared state for the Ask panel: whether it is open, what it is asking about,
// and a question another screen wants asked straight away.

import { createContext, useCallback, useContext, useEffect, useMemo, useState, type ReactNode } from 'react'

export interface AskScope {
  householdId: string | null
  planId: string | null
  /** Plain words for the header, for example "The Adeyemi-Clarke household". */
  label: string | null
}

const BOOK: AskScope = { householdId: null, planId: null, label: null }

interface AskState {
  open: boolean
  setOpen: (open: boolean) => void
  toggle: () => void
  scope: AskScope
  setScope: (scope: AskScope) => void
  /** Open the panel and ask this question at once. */
  askNow: (question: string) => void
  queued: string | null
  takeQueued: () => void
}

const Ctx = createContext<AskState | null>(null)

export function AskProvider({ children }: { children: ReactNode }) {
  const [open, setOpen] = useState(false)
  const [scope, setScope] = useState<AskScope>(BOOK)
  const [queued, setQueued] = useState<string | null>(null)
  const toggle = useCallback(() => setOpen((o) => !o), [])
  const askNow = useCallback((question: string) => {
    setQueued(question)
    setOpen(true)
  }, [])
  const takeQueued = useCallback(() => setQueued(null), [])
  const value = useMemo(
    () => ({ open, setOpen, toggle, scope, setScope, askNow, queued, takeQueued }),
    [open, toggle, scope, askNow, queued, takeQueued],
  )
  return <Ctx.Provider value={value}>{children}</Ctx.Provider>
}

export function useAsk(): AskState {
  const value = useContext(Ctx)
  if (!value) throw new Error('useAsk must be used inside AskProvider')
  return value
}

/** A screen calls this to tell Ask what is on screen. It resets when the screen goes. */
export function useAskScope(householdId: string | null, planId: string | null, label: string | null): void {
  const { setScope } = useAsk()
  useEffect(() => {
    setScope({ householdId, planId, label })
    return () => setScope(BOOK)
  }, [householdId, planId, label, setScope])
}
