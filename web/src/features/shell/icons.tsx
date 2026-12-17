// Line icons for the rail, drawn on a 20px grid.

const base = { width: 18, height: 18, viewBox: '0 0 20 20', fill: 'none', stroke: 'currentColor', strokeWidth: 1.5, strokeLinecap: 'round', strokeLinejoin: 'round', 'aria-hidden': true } as const

export const QueueIcon = () => (
  <svg {...base}>
    <path d="M3 5h14M3 10h14M3 15h9" />
  </svg>
)
export const InsightIcon = () => (
  <svg {...base}>
    <path d="M10 2.5 17.5 10 10 17.5 2.5 10Z" />
    <path d="M10 7v6M7 10h6" />
  </svg>
)
export const HouseholdIcon = () => (
  <svg {...base}>
    <path d="M3 9.5 10 3.5l7 6V17H3Z" />
    <path d="M8 17v-5h4v5" />
  </svg>
)
export const AuditIcon = () => (
  <svg {...base}>
    <circle cx="10" cy="10" r="7" />
    <path d="M10 6v4.2l2.8 1.8" />
  </svg>
)
export const ControlsIcon = () => (
  <svg {...base}>
    <path d="M10 2.5 16.5 5v4.6c0 3.7-2.6 6.6-6.5 7.9-3.9-1.3-6.5-4.2-6.5-7.9V5Z" />
    <path d="m7.3 10 1.9 1.9 3.5-3.8" />
  </svg>
)
export const AskIcon = () => (
  <svg {...base}>
    <path d="M3.5 4.5h13v9h-7L6 16.5v-3H3.5Z" />
    <path d="M7 8h6M7 10.5h3.5" />
  </svg>
)
export const ArrowIcon = () => (
  <svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" strokeWidth="1.5" strokeLinecap="round" strokeLinejoin="round" aria-hidden="true">
    <path d="M2 7h10M8 3l4 4-4 4" />
  </svg>
)
