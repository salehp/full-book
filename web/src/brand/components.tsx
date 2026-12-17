// The small set of brand components every screen is built from.

import { useEffect, useRef, type ButtonHTMLAttributes, type ReactNode } from 'react'
import { Link, type LinkProps } from 'react-router'
import { ApiError } from '../api/errors'
import type { Lane, PlanStatus } from '../api/types'
import { money } from '../lib/format'
import { laneLabel, laneMeaning, statusLabel } from '../lib/labels'

type Variant = 'default' | 'primary' | 'quiet' | 'danger'

function buttonClass(variant: Variant, small: boolean, extra?: string): string {
  return ['fb-btn', variant !== 'default' && `fb-btn--${variant}`, small && 'fb-btn--sm', extra].filter(Boolean).join(' ')
}

interface ButtonProps extends ButtonHTMLAttributes<HTMLButtonElement> {
  variant?: Variant
  small?: boolean
}

export function Button({ variant = 'default', small = false, className, type = 'button', ...rest }: ButtonProps) {
  return <button type={type} className={buttonClass(variant, small, className)} {...rest} />
}

export function ButtonLink({ variant = 'default', small = false, className, ...rest }: LinkProps & { variant?: Variant; small?: boolean }) {
  return <Link className={buttonClass(variant, small, className)} {...rest} />
}

export type Tone = 'neutral' | 'green' | 'brass' | 'rust' | 'slate'

export function Tag({ tone = 'neutral', plain = false, title, children }: { tone?: Tone; plain?: boolean; title?: string; children: ReactNode }) {
  return (
    <span className={`fb-tag${tone !== 'neutral' ? ` fb-tag--${tone}` : ''}${plain ? ' fb-tag--plain' : ''}`} title={title}>
      {children}
    </span>
  )
}

const laneTone: Record<Lane, Tone> = { fast: 'green', full_review: 'brass', data_request: 'slate', hold: 'neutral' }

export function LaneTag({ lane }: { lane: Lane }) {
  // Hovering a lane tag says what the lane means.
  return (
    <Tag tone={laneTone[lane]} title={laneMeaning[lane]}>
      {laneLabel[lane]}
    </Tag>
  )
}

const statusTone: Record<PlanStatus, Tone> = {
  drafting: 'brass',
  ready: 'brass',
  needs_data: 'slate',
  held: 'neutral',
  approved: 'green',
  released: 'green',
  rejected: 'rust',
  failed: 'rust',
}

export function StatusTag({ status }: { status: PlanStatus }) {
  return <Tag tone={statusTone[status]}>{statusLabel[status]}</Tag>
}

export function Eyebrow({ children, as: As = 'p' }: { children: ReactNode; as?: 'p' | 'span' | 'h2' | 'h3' }) {
  return <As className="fb-eyebrow">{children}</As>
}

export function Kbd({ children }: { children: ReactNode }) {
  return <kbd className="fb-kbd">{children}</kbd>
}

export function Money({ value }: { value: number | null | undefined }) {
  return <span className="num">{money(value)}</span>
}

/** A numbered citation mark. Pressing it shows the record behind the sentence. */
export function Cite({ number, pressed, onClick, label }: { number: number; pressed?: boolean; onClick?: () => void; label: string }) {
  return (
    <button
      type="button"
      className="fb-cite"
      aria-pressed={pressed ?? false}
      aria-label={`Record ${number}: ${label}`}
      title={label}
      onClick={(e) => {
        e.stopPropagation()
        onClick?.()
      }}
    >
      {number}
    </button>
  )
}

/** The brass diamond that marks the agent's own words. */
export function AgentLabel({ children = 'Agent' }: { children?: ReactNode }) {
  return (
    <span className="fb-agent">
      <svg width="9" height="9" viewBox="0 0 10 10" aria-hidden="true">
        <path d="M5 0 10 5 5 10 0 5Z" fill="#a9802f" />
      </svg>
      {children}
    </span>
  )
}

export function Note({ tone, children, role }: { tone?: 'refusal' | 'pass' | 'wait' | 'data'; children: ReactNode; role?: 'alert' | 'status' }) {
  return (
    <div className={`fb-note${tone ? ` fb-note--${tone}` : ''}`} role={role}>
      {children}
    </div>
  )
}

export function Loading({ label = 'Loading', lines = 5 }: { label?: string; lines?: number }) {
  const widths = ['62%', '88%', '74%', '91%', '55%', '80%', '68%']
  return (
    <div className="fb-skeleton" role="status" aria-live="polite">
      <span className="sr-only">{label}</span>
      {Array.from({ length: lines }, (_, i) => (
        <span key={i} style={{ width: widths[i % widths.length] }} />
      ))}
    </div>
  )
}

export function EmptyState({ title, children }: { title: string; children?: ReactNode }) {
  return (
    <div className="fb-state">
      <svg className="fb-state__glyph" viewBox="0 0 44 44" fill="none" stroke="currentColor" strokeWidth="1.5" aria-hidden="true">
        <rect x="6" y="5" width="32" height="34" rx="2" />
        <path d="M22 5v34M11 14h6M11 21h6M27 14h6" />
      </svg>
      <h2>{title}</h2>
      {children}
    </div>
  )
}

export function ErrorState({ error, onRetry, what = 'this page' }: { error: unknown; onRetry?: () => void; what?: string }) {
  const unreachable = error instanceof ApiError && error.status === 0
  const missing = error instanceof ApiError && error.status === 404
  const message = error instanceof Error ? error.message : 'Something went wrong.'
  return (
    <div className="fb-state fb-state--error" role="alert">
      <Eyebrow>{missing ? 'Not found' : unreachable ? 'No connection' : 'Something went wrong'}</Eyebrow>
      <h2>{missing ? `We could not find ${what}.` : `We could not load ${what}.`}</h2>
      <p>{message}</p>
      {unreachable && (
        <p className="muted">
          Start the stack with <span className="mono">make up</span> in the repository, then try again.
        </p>
      )}
      {onRetry && !missing && <Button onClick={onRetry}>Try again</Button>}
    </div>
  )
}

interface DialogProps {
  open: boolean
  onClose: () => void
  title: string
  eyebrow?: ReactNode
  children: ReactNode
  footer?: ReactNode
  wide?: boolean
}

/** A modal on the native dialog element, so focus is held and Esc closes it. */
export function Dialog({ open, onClose, title, eyebrow, children, footer, wide }: DialogProps) {
  const ref = useRef<HTMLDialogElement>(null)
  useEffect(() => {
    const el = ref.current
    if (!el) return
    if (open && !el.open) el.showModal()
    if (!open && el.open) el.close()
  }, [open])
  return (
    <dialog
      ref={ref}
      className={`fb-dialog${wide ? ' fb-dialog--wide' : ''}`}
      aria-label={title}
      onClose={onClose}
      onClick={(e) => {
        if (e.target === ref.current) onClose()
      }}
    >
      {open && (
        <>
          <div className="fb-dialog__head">
            <div>
              {eyebrow && <Eyebrow>{eyebrow}</Eyebrow>}
              <h2>{title}</h2>
            </div>
            <button type="button" className="fb-iconbtn" aria-label="Close" onClick={onClose}>
              <CloseIcon />
            </button>
          </div>
          <div className="fb-dialog__body">{children}</div>
          {footer && <div className="fb-dialog__foot">{footer}</div>}
        </>
      )}
    </dialog>
  )
}

export function CloseIcon() {
  return (
    <svg width="14" height="14" viewBox="0 0 14 14" fill="none" stroke="currentColor" strokeWidth="1.6" aria-hidden="true">
      <path d="M2 2l10 10M12 2 2 12" />
    </svg>
  )
}
