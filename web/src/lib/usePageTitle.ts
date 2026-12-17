import { useEffect } from 'react'

/** Sets the browser tab title for a screen. */
export function usePageTitle(title: string | undefined): void {
  useEffect(() => {
    document.title = title ? `${title} · Full Book` : 'Full Book'
  }, [title])
}
