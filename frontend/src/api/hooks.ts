import { useMutation, useQuery } from "@tanstack/react-query"

import { apiClient } from "@/api/client"
import type {
  AttackTemplate,
  CurrentUser,
  DashboardSummary,
  DictionarySummary,
  EvalRun,
  Page,
  RequestSummary,
  TokenResponse,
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

export function useEvents(filters: Record<string, string | number | undefined> = {}) {
  return useQuery({
    queryKey: ["events", filters],
    queryFn: async () =>
      (await apiClient.get<Page<RequestSummary>>("/api/v1/events/requests", { params: filters }))
        .data,
  })
}

export function useDashboardSummary(range = "24h") {
  return useQuery({
    queryKey: ["dashboard", "summary", range],
    queryFn: async () =>
      (await apiClient.get<DashboardSummary>("/api/v1/dashboard/summary", { params: { range } }))
        .data,
    refetchInterval: 10_000,
    refetchIntervalInBackground: false,
  })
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
