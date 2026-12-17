// The frame around every screen: the green spine on the left, the page, and
// the Ask panel. It also owns the shortcuts that work everywhere.

import { useQueryClient } from '@tanstack/react-query'
import { useEffect, useState, type ReactNode } from 'react'
import { NavLink, useLocation } from 'react-router'
import { MOCK } from '../../api/client'
import { useStatus } from '../../api/hooks'
import { currentUserId, setCurrentUserId } from '../../api/session'
import { Kbd, Wordmark } from '../../brand'
import { AskPanel } from '../ask/AskPanel'
import { useAsk } from '../ask/AskContext'
import { AskIcon, AuditIcon, ControlsIcon, HouseholdIcon, InsightIcon, QueueIcon } from './icons'

const DESTINATIONS = [
  { to: '/', label: 'Morning queue', icon: <QueueIcon />, end: true },
  { to: '/insights', label: 'Insights', icon: <InsightIcon />, end: false },
  { to: '/households', label: 'Households', icon: <HouseholdIcon />, end: false },
  { to: '/audit', label: 'Audit trail', icon: <AuditIcon />, end: false },
  { to: '/controls', label: 'Controls', icon: <ControlsIcon />, end: false },
]

const isMac = typeof navigator !== 'undefined' && /Mac|iPhone|iPad/.test(navigator.platform)

function initials(name: string): string {
  return name
    .split(' ')
    .map((part) => part[0])
    .join('')
    .slice(0, 2)
}

export function Shell({ children }: { children: ReactNode }) {
  const ask = useAsk()
  const status = useStatus()
  const client = useQueryClient()
  const location = useLocation()
  const [userId, setUserId] = useState(currentUserId())
  const { toggle, setOpen, open } = ask

  useEffect(() => {
    const onKey = (e: KeyboardEvent) => {
      if ((e.metaKey || e.ctrlKey) && e.key.toLowerCase() === 'k') {
        e.preventDefault()
        toggle()
      } else if (e.key === 'Escape' && open && !document.querySelector('dialog[open]')) {
        setOpen(false)
      }
    }
    window.addEventListener('keydown', onKey)
    return () => window.removeEventListener('keydown', onKey)
  }, [toggle, setOpen, open])

  // A new screen starts at the top.
  useEffect(() => {
    document.getElementById('main')?.scrollTo({ top: 0 })
  }, [location.pathname])

  const switchUser = () => {
    const next = userId === 'advisor-1' ? 'supervisor-1' : 'advisor-1'
    setCurrentUserId(next)
    setUserId(next)
    void client.invalidateQueries()
  }

  const user = status.data?.user
  const onPlanScreens = location.pathname.startsWith('/plans/') || location.pathname.startsWith('/runs/')

  return (
    <div className="shell" data-ask={open ? 'open' : 'closed'}>
      <a className="skip" href="#main">
        Skip to content
      </a>
      <nav className="rail" aria-label="Main">
        <NavLink to="/" className="rail__brand" aria-label="Full Book, morning queue">
          <Wordmark on="spine" height={28} />
        </NavLink>
        <p className="rail__bank">
          {status.data?.bank_name ?? 'Harbourline Bank'}
          <span>A fictional bank. All data is generated.</span>
        </p>

        <ul className="rail__nav">
          {DESTINATIONS.map((d) => (
            <li key={d.to}>
              <NavLink to={d.to} end={d.end} className={({ isActive }) => `rail__link${isActive || (d.to === '/' && onPlanScreens) ? ' is-active' : ''}`}>
                {d.icon}
                {d.label}
              </NavLink>
            </li>
          ))}
          <li className="rail__ask">
            <button type="button" className={`rail__link${open ? ' is-active' : ''}`} aria-expanded={open} aria-controls="ask-panel" onClick={toggle}>
              <AskIcon />
              Ask the agent
              <span className="rail__keys">
                <Kbd>{isMac ? '⌘' : 'Ctrl'}</Kbd>
                <Kbd>K</Kbd>
              </span>
            </button>
          </li>
        </ul>

        <div className="rail__foot">
          {status.data?.model.scripted && (
            <p className="rail__model" title="No model key is set. The scripted model follows fixed steps and gives the same result every time. It uses the same tools and the same policy rules as a language model.">
              Scripted model
              <span>Stands in for a language model. Same tools, same rules.</span>
            </p>
          )}
          {MOCK && (
            <p className="rail__model">
              Mock data
              <span>The app is running with no backend.</span>
            </p>
          )}
          <div className="rail__user">
            <span className="rail__avatar" aria-hidden="true">
              {user ? initials(user.name) : ''}
            </span>
            <span className="rail__who">
              <strong>{user?.name ?? (status.error ? 'Not connected' : 'Connecting')}</strong>
              <span>{user?.title ?? ''}</span>
            </span>
          </div>
          <button type="button" className="rail__switch" onClick={switchUser} aria-pressed={userId === 'supervisor-1'} aria-label="Act as the supervisor" title="There is no sign-in. Two seeded users stand in for the advisor and the supervisor.">
            <span className="rail__switch-long">{userId === 'advisor-1' ? 'Act as the supervisor' : 'Back to the advisor'}</span>
            <span className="rail__switch-short">Switch</span>
          </button>
          {/* There is no reset button. The reset is an admin job with the table owner's
              credential, and the app does not hold that credential. */}
          <p className="rail__reset-note" title="The demo reset is an admin job. The app has no reset endpoint.">
            To reset the demo, run <code>make demo-reset</code> in the repository.
          </p>
        </div>
      </nav>

      <main id="main" className="main" tabIndex={-1}>
        {children}
      </main>

      <AskPanel />
    </div>
  )
}
