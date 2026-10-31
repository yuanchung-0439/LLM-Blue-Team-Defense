import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { apiClient } from "@/api/client"
import type { GuardSchemaItem, PolicyConfig } from "@/components/policy/schema"

export interface PolicyItem {
  id: string
  name: string
  description: string | null
}

export interface PolicyVersionItem {
  id: string
  policy_id: string
  version: number
  config: PolicyConfig
}

export interface ActivePolicy {
  policy_id: string | null
  policy_name: string | null
  version_id: string | null
  version: number | null
}

export const ACTIVE_POLICY_KEY = ["policies", "active"] as const

export function useActivePolicy(enabled = true) {
  return useQuery({
    queryKey: ACTIVE_POLICY_KEY,
    queryFn: async () => (await apiClient.get<ActivePolicy>("/api/v1/policies/active")).data,
    enabled,
    refetchInterval: 30_000,
  })
}

export function usePolicies() {
  return useQuery({
    queryKey: ["policies"],
    queryFn: async () => (await apiClient.get<PolicyItem[]>("/api/v1/policies")).data,
  })
}

export function usePolicyVersions(policyId: string | undefined) {
  return useQuery({
    queryKey: ["policies", policyId, "versions"],
    queryFn: async () =>
      (await apiClient.get<PolicyVersionItem[]>(`/api/v1/policies/${policyId}/versions`)).data,
    enabled: Boolean(policyId),
  })
}

export function useGuardSchemas() {
  return useQuery({
    queryKey: ["guards", "schemas"],
    queryFn: async () => (await apiClient.get<GuardSchemaItem[]>("/api/v1/guards")).data,
    staleTime: 5 * 60_000,
  })
}

/** 儲存為新版本並啟用（後端：建立版本 → PolicyEngine.activate → 熱更新）。 */
export function useSaveAndActivate(policyId: string | undefined) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async (config: PolicyConfig) => {
      const body: Partial<PolicyConfig> = { ...config }
      delete body.version // 版本號由後端決定
      const created = (
        await apiClient.post<PolicyVersionItem>(`/api/v1/policies/${policyId}/versions`, body)
      ).data
      await apiClient.post(`/api/v1/policies/${policyId}/activate`, { version_id: created.id })
      return created
    },
    onSuccess: async () => {
      await client.invalidateQueries({ queryKey: ["policies"] })
    },
  })
}
