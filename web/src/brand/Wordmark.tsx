// The Full Book mark and wordmark.
// The mark is a ledger page seen flat: two columns, every line filled.
// The last line is brass. It is the one that waits for a signature.

interface MarkProps {
  size?: number
  /** "spine" is for the dark green rail, "paper" for light backgrounds. */
  on?: 'spine' | 'paper'
}

export function Mark({ size = 28, on = 'paper' }: MarkProps) {
  const page = on === 'spine' ? '#fbf8f2' : '#1d4b39'
  const line = on === 'spine' ? '#1d4b39' : '#fbf8f2'
  const brass = on === 'spine' ? '#a9802f' : '#d2a85a'
  return (
    <svg width={size} height={size} viewBox="0 0 32 32" aria-hidden="true" focusable="false">
      <rect width="32" height="32" rx="5" fill={page} />
      <rect x="7" y="9" width="8" height="2.4" fill={line} />
      <rect x="7" y="14.8" width="8" height="2.4" fill={line} />
      <rect x="7" y="20.6" width="8" height="2.4" fill={line} />
      <rect x="17" y="9" width="8" height="2.4" fill={line} />
      <rect x="17" y="14.8" width="8" height="2.4" fill={line} />
      <rect x="17" y="20.6" width="8" height="2.4" fill={brass} />
    </svg>
  )
}

export function Wordmark({ on = 'paper', height = 30 }: { on?: 'spine' | 'paper'; height?: number }) {
  const ink = on === 'spine' ? '#fbf8f2' : '#1a1f1b'
  const page = on === 'spine' ? '#fbf8f2' : '#1d4b39'
  const line = on === 'spine' ? '#1d4b39' : '#fbf8f2'
  const brass = on === 'spine' ? '#a9802f' : '#d2a85a'
  return (
    <svg height={height} viewBox="0 0 148 32" role="img" aria-label="Full Book" focusable="false">
      <rect width="32" height="32" rx="5" fill={page} />
      <rect x="7" y="9" width="8" height="2.4" fill={line} />
      <rect x="7" y="14.8" width="8" height="2.4" fill={line} />
      <rect x="7" y="20.6" width="8" height="2.4" fill={line} />
      <rect x="17" y="9" width="8" height="2.4" fill={line} />
      <rect x="17" y="14.8" width="8" height="2.4" fill={line} />
      <rect x="17" y="20.6" width="8" height="2.4" fill={brass} />
      <text
        x="43"
        y="23.5"
        fill={ink}
        fontFamily="'Fraunces Variable', Georgia, serif"
        fontSize="23"
        fontWeight="480"
        letterSpacing="-0.45"
        style={{ fontVariationSettings: "'opsz' 60" }}
      >
        Full
        <tspan dx="5" fontStyle="italic" fontWeight="420">
          Book
        </tspan>
      </text>
    </svg>
  )
}
