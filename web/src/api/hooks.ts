// TanStack Query hooks, one per API call. Screens use these, not the client.

import { keepPreviousData, useMutation, useQuery, useQueryClient } from '@tanstack/react-query'
import { api, type AuditQuery } from './client'
import type { ApproveRequest, AskRequest, DraftKind, EditValidationRequest, RejectRequest } from './types'

export const useStatus = () => useQuery({ queryKey: ['status'], queryFn: () => api.status(), staleTime: 60_000 })
export const useMetrics = () => useQuery({ queryKey: ['metrics'], queryFn: () => api.metrics() })
export const useQueue = () => useQuery({ queryKey: ['queue'], queryFn: () => api.queue() })
export const usePlan = (planId: string) => useQuery({ queryKey: ['plan', planId], queryFn: () => api.plan(planId) })
export const usePlanAudit = (planId: string, enabled = true) =>
  useQuery({ queryKey: ['plan-audit', planId], queryFn: () => api.planAudit(planId), enabled })
export const usePlanDraft = (planId: string, enabled: boolean, kind: DraftKind = 'plan') =>
  useQuery({ queryKey: ['plan-draft', planId, kind], queryFn: () => api.planDraft(planId, kind), enabled })
export const useRun = (runId: string) => useQuery({ queryKey: ['run', runId], queryFn: () => api.run(runId) })
export const useHouseholds = (covered?: boolean) =>
  useQuery({ queryKey: ['households', covered ?? 'all'], queryFn: () => api.households(covered), staleTime: 60_000 })
export const useHousehold = (householdId: string) =>
  useQuery({
    queryKey: ['household', householdId],
    queryFn: () => api.household(householdId),
    enabled: householdId !== '',
  })
export const useInsights = () => useQuery({ queryKey: ['insights'], queryFn: () => api.insights() })
/** The audit trail as the server filters it. The last answer stays on screen while a new filter loads. */
export const useAudit = (query: AuditQuery = {}, enabled = true) =>
  useQuery({ queryKey: ['audit', query], queryFn: () => api.audit(query), enabled, placeholderData: keepPreviousData })
export const useAuditFilters = () => useQuery({ queryKey: ['audit-filters'], queryFn: () => api.auditFilters() })
export const useControls = () => useQuery({ queryKey: ['controls'], queryFn: () => api.controls(), staleTime: 60_000 })
export const useAskSuggestions = (householdId: string | null, planId: string | null, enabled: boolean) =>
  useQuery({
    queryKey: ['ask-suggestions', householdId, planId],
    queryFn: () => api.askSuggestions({ householdId, planId }),
    enabled,
    staleTime: 60_000,
  })

/** After a decision, everything that counts plans or events is out of date. */
function useRefreshAfterDecision(planId: string) {
  const client = useQueryClient()
  return () =>
    Promise.all(
      [['queue'], ['metrics'], ['plan-audit', planId], ['plan-draft', planId], ['audit'], ['audit-filters'], ['insights'], ['household']].map((queryKey) =>
        client.invalidateQueries({ queryKey }),
      ),
    )
}

export function useApprove(planId: string) {
  const client = useQueryClient()
  const refresh = useRefreshAfterDecision(planId)
  return useMutation({
    mutationFn: (body: ApproveRequest) => api.approve(planId, body),
    onSuccess: (detail) => {
      client.setQueryData(['plan', planId], detail)
      void refresh()
    },
  })
}

export function useReject(planId: string) {
  const client = useQueryClient()
  const refresh = useRefreshAfterDecision(planId)
  return useMutation({
    mutationFn: (body: RejectRequest) => api.reject(planId, body),
    onSuccess: (detail) => {
      client.setQueryData(['plan', planId], detail)
      void refresh()
    },
  })
}

export function useValidateEdits(planId: string) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: (body: EditValidationRequest) => api.validateEdits(planId, body),
    onSuccess: () => void client.invalidateQueries({ queryKey: ['plan-audit', planId] }),
  })
}

export function useStartRun() {
  return useMutation({ mutationFn: (householdId: string) => api.startRun(householdId) })
}

export function useAsk() {
  return useMutation({ mutationFn: (body: AskRequest) => api.ask(body) })
}
