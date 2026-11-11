import { useMutation, useQuery } from "@tanstack/react-query"

import { apiClient } from "@/api/client"
import type {
  AttackTemplate,
  CategoryMetric,
  CurrentUser,
  DashboardInterval,
  DashboardMetric,
  DashboardRange,
  Decision,
  DictionarySummary,
  EvalRun,
  GuardMetric,
  Page,
  RequestDetail,
  RequestSummary,
  SecurityEventFilters,
  SecurityEventResponse,
  SummaryResponse,
  SystemInfo,
  TimeseriesPoint,
  TokenResponse,
  TopUserMetric,
} from "@/api/types"

export function useLogin() {
  return useMutation({
    mutationFn: async (credentials: { username: string; password: string }) =>
      (await apiClient.post<TokenResponse>("/api/v1/auth/login", credentials)).data,
  })
}

export function useCurrentUser(enabled = true) {
  return useQuery({
    queryKey: ["auth", "me"],
    queryFn: async () => (await apiClient.get<CurrentUser>("/api/v1/auth/me")).data,
    enabled,
    retry: false,
  })
}

export function useSystemInfo(enabled = true) {
  return useQuery({
    queryKey: ["system", "info"],
    queryFn: async () => (await apiClient.get<SystemInfo>("/api/v1/system/info")).data,
    enabled,
  })
}

export function useEvents(filters: Record<string, string | number | undefined> = {}) {
  return useQuery({
    queryKey: ["events", filters],
    queryFn: async () =>
      (await apiClient.get<Page<RequestSummary>>("/api/v1/events/requests", { params: filters }))
        .data,
  })
}

export function useRequestDetail(requestId: string | undefined) {
  return useQuery({
    queryKey: ["events", "requests", requestId],
    queryFn: async () =>
      (await apiClient.get<RequestDetail>(`/api/v1/events/requests/${encodeURIComponent(requestId ?? "")}`))
        .data,
    enabled: Boolean(requestId),
  })
}

export function useSecurityEvents(filters: SecurityEventFilters = {}) {
  return useQuery({
    queryKey: ["events", "security", filters],
    queryFn: async () =>
      (await apiClient.get<Page<SecurityEventResponse>>("/api/v1/events/security", { params: filters }))
        .data,
  })
}

export function useDashboardSummary(range: DashboardRange = "24h") {
  return useQuery({
    queryKey: ["dashboard", "summary", range],
    queryFn: async () =>
      (await apiClient.get<SummaryResponse>("/api/v1/dashboard/summary", { params: { range } }))
        .data,
    refetchInterval: 10_000,
    refetchIntervalInBackground: false,
  })
}

export function useDashboardTimeseries(
  metric: DashboardMetric,
  interval: DashboardInterval,
  range: DashboardRange,
  refetchInterval?: number,
) {
  return useQuery({
    queryKey: ["dashboard", "timeseries", metric, interval, range],
    queryFn: async () =>
      (await apiClient.get<TimeseriesPoint[]>("/api/v1/dashboard/timeseries", {
        params: { metric, interval, range },
      })).data,
    refetchInterval,
  })
}

export function useDashboardByGuard(range: DashboardRange) {
  return useQuery({
    queryKey: ["dashboard", "by-guard", range],
    queryFn: async () =>
      (await apiClient.get<GuardMetric[]>("/api/v1/dashboard/by-guard", { params: { range } })).data,
    refetchInterval: ({ state }) => (state.status === "error" ? 30_000 : false),
  })
}

export function useDashboardByCategory(range: DashboardRange) {
  return useQuery({
    queryKey: ["dashboard", "by-category", range],
    queryFn: async () =>
      (await apiClient.get<CategoryMetric[]>("/api/v1/dashboard/by-category", { params: { range } }))
        .data,
    refetchInterval: ({ state }) => (state.status === "error" ? 30_000 : false),
  })
}

export function useDashboardTopUsers(range: DashboardRange, limit: number) {
  return useQuery({
    queryKey: ["dashboard", "top-users", range, limit],
    queryFn: async () =>
      (await apiClient.get<TopUserMetric[]>("/api/v1/dashboard/top-users", { params: { range, limit } }))
        .data,
    refetchInterval: ({ state }) => (state.status === "error" ? 30_000 : false),
  })
}

export function useDemoActions() {
  const reset = useMutation({
    mutationFn: async () =>
      (await apiClient.post<{
        status: "reset"
        deleted: Record<string, number>
        active_policy: string
        active_policy_version: number
        sirius_keyword_present: boolean
      }>("/api/v1/demo/reset")).data,
  })
  const warmup = useMutation({
    mutationFn: async () =>
      (await apiClient.post<{
        status: "ready"
        decision: Decision
        guards: number
        llm_called: boolean
        latency_ms: number
      }>("/api/v1/demo/warmup")).data,
  })
  const startTraffic = useMutation({
    mutationFn: async (options?: { model?: string }) =>
      (await apiClient.post<{ status: "running" | "already_running" }>("/api/v1/demo/traffic", options))
        .data,
  })
  const stopTraffic = useMutation({
    mutationFn: async () =>
      (await apiClient.delete<{ status: "stopped" }>("/api/v1/demo/traffic")).data,
  })
  return { reset, warmup, startTraffic, stopTraffic }
}

export function useDictionaries() {
  return useQuery({
    queryKey: ["dictionaries"],
    queryFn: async () =>
      (await apiClient.get<DictionarySummary[]>("/api/v1/dictionaries")).data,
  })
}

export function useEvalRun(runId: string | undefined) {
  return useQuery({
    queryKey: ["eval", "run", runId],
    queryFn: async () =>
      (await apiClient.get<EvalRun>(`/api/v1/eval/runs/${runId}`)).data,
    enabled: Boolean(runId),
    refetchInterval: ({ state }) => (state.data?.status === "running" ? 1_000 : false),
  })
}

export function useAttackTemplates() {
  return useQuery({
    queryKey: ["playground", "attack-templates"],
    queryFn: async () =>
      (
        await apiClient.get<{ categories: string[]; templates: AttackTemplate[] }>(
          "/api/v1/playground/attack-templates",
        )
      ).data,
  })
}

export function useLoadDemoSnapshot() {
  return useMutation({
    mutationFn: async (stepId: string) =>
      (await apiClient.get<{
        step_id: string
        response: string
        metadata: Record<string, unknown>
      }>(`/api/v1/demo/snapshots/${encodeURIComponent(stepId)}`)).data,
  })
}
