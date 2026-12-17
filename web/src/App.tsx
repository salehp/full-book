import { Component, type ReactNode } from 'react'
import { Route, Routes } from 'react-router'
import { ButtonLink, EmptyState, ErrorState } from './brand'
import { AskProvider } from './features/ask/AskContext'
import { AuditPage } from './features/audit/AuditPage'
import { ControlsPage } from './features/controls/ControlsPage'
import { HouseholdPage } from './features/household/HouseholdPage'
import { HouseholdsPage } from './features/household/HouseholdsPage'
import { InsightsPage } from './features/insights/InsightsPage'
import { QueuePage } from './features/queue/QueuePage'
import { PlanPage } from './features/review/PlanPage'
import { RunPage } from './features/run/RunPage'
import { Shell } from './features/shell/Shell'
import { usePageTitle } from './lib/usePageTitle'

class Boundary extends Component<{ children: ReactNode }, { error: unknown }> {
  state = { error: null as unknown }
  static getDerivedStateFromError(error: unknown) {
    return { error }
  }
  render() {
    if (this.state.error) {
      return (
        <div className="page">
          <ErrorState error={this.state.error} what="this screen" onRetry={() => this.setState({ error: null })} />
        </div>
      )
    }
    return this.props.children
  }
}

function NotFound() {
  usePageTitle('Page not found')
  return (
    <div className="page">
      <EmptyState title="There is no page at this address.">
        <p>The morning queue is the place to start.</p>
        <ButtonLink to="/" variant="primary">
          Open the morning queue
        </ButtonLink>
      </EmptyState>
    </div>
  )
}

export function App() {
  return (
    <AskProvider>
      <Shell>
        <Boundary>
          <Routes>
            <Route path="/" element={<QueuePage />} />
            <Route path="/plans/:planId" element={<PlanPage />} />
            <Route path="/runs/:runId" element={<RunPage />} />
            <Route path="/insights" element={<InsightsPage />} />
            <Route path="/households" element={<HouseholdsPage />} />
            <Route path="/households/:householdId" element={<HouseholdPage />} />
            <Route path="/audit" element={<AuditPage />} />
            <Route path="/controls" element={<ControlsPage />} />
            <Route path="*" element={<NotFound />} />
          </Routes>
        </Boundary>
      </Shell>
    </AskProvider>
  )
}
