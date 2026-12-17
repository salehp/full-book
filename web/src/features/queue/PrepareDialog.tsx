import { useState } from 'react'
import { useHouseholds, useStatus } from '../../api/hooks'
import { Button, Dialog, Note } from '../../brand'
import { usePrepare } from '../run/usePrepare'

const DEMO_HOUSEHOLD = 'HH-0007'

export function PrepareDialog({ open, onClose }: { open: boolean; onClose: () => void }) {
  const households = useHouseholds(false)
  const status = useStatus()
  const { prepare, pendingFor, error } = usePrepare()
  const [choice, setChoice] = useState(DEMO_HOUSEHOLD)
  const list = households.data ?? []
  const selected = list.some((h) => h.household_id === choice) ? choice : (list[0]?.household_id ?? '')
  const scripted = status.data ? status.data.model.scripted || !status.data.live_runs_available : false

  return (
    <Dialog
      open={open}
      onClose={onClose}
      eyebrow="Live run"
      title="Prepare a plan now"
      footer={
        <>
          <Button onClick={onClose}>Cancel</Button>
          <Button variant="primary" disabled={!selected || pendingFor != null} onClick={() => prepare(selected)}>
            {pendingFor ? 'Starting' : 'Start the run'}
          </Button>
        </>
      }
    >
      <p>The planner agent works through one household while you watch: what it reads, what it proposes, what the policy rules refuse, and how it re-plans. The finished plan then waits in the morning queue for review.</p>
      <label className="fb-field">
        <span>Household</span>
        <select className="fb-select" value={selected} onChange={(e) => setChoice(e.target.value)} disabled={households.isPending}>
          {list.map((h) => (
            <option key={h.household_id} value={h.household_id}>
              {h.name} ({h.household_id}), {h.city}
            </option>
          ))}
        </select>
      </label>
      <p className="muted">Only households with no advisor are listed. A second run for a household makes a new plan. The earlier plan stays on the household's page.</p>
      {scripted && <Note tone="wait">This run uses the scripted model. It follows fixed steps and uses the same tools and the same policy rules as a language model. Set a model key to use a language model instead.</Note>}
      {households.error && <Note tone="refusal" role="alert">The list of households could not be loaded. {households.error.message}</Note>}
      {error && <Note tone="refusal" role="alert">The run could not be started. {error.message}</Note>}
    </Dialog>
  )
}
