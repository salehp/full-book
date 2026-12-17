// Who the app is acting as. The backend has two seeded users and reads the
// X-User header. There is no sign-in: role separation is simulated.

export type UserId = 'advisor-1' | 'supervisor-1'

const KEY = 'fullbook.user'

// Used when the browser's storage cannot be read or written. The choice then
// lasts until the page reloads.
let remembered: UserId = 'advisor-1'

export function currentUserId(): UserId {
  try {
    const stored = localStorage.getItem(KEY)
    if (stored === 'supervisor-1' || stored === 'advisor-1') return stored
  } catch {
    // No storage. Fall through to the value kept in memory.
  }
  return remembered
}

export function setCurrentUserId(id: UserId): void {
  remembered = id
  try {
    localStorage.setItem(KEY, id)
  } catch {
    // Storage can be blocked. The choice is kept in memory instead.
  }
}
