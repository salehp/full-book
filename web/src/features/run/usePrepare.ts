import { useNavigate } from 'react-router'
import { useStartRun } from '../../api/hooks'

/** Start a plan run for one household and go to the live view. */
export function usePrepare() {
  const navigate = useNavigate()
  const start = useStartRun()
  return {
    prepare: (householdId: string) => start.mutate(householdId, { onSuccess: (run) => navigate(`/runs/${run.run_id}`) }),
    pendingFor: start.isPending ? start.variables : null,
    error: start.error,
  }
}
