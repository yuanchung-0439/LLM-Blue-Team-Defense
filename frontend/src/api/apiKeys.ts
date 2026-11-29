import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { apiClient } from "@/api/client"
import type { ApiKeyCreated, ApiKeyInput, ApiKeySummary } from "@/api/types"

const path = "/api/v1/api-keys"
const key = ["api-keys"] as const

export function useApiKeys() {
  return useQuery({
    queryKey: key,
    queryFn: async ({ signal }) => (await apiClient.get<ApiKeySummary[]>(path, { signal })).data,
  })
}

export function useCreateApiKey() {
  const client = useQueryClient()
  return async (body: ApiKeyInput) => {
    // 明文直接交給對話框，避免進入請求快取。
    const { data } = await apiClient.post<ApiKeyCreated>(path, body)
    void client.invalidateQueries({ queryKey: key })
    return data.key
  }
}

export function useRevokeApiKey() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async (id: string) => { await apiClient.delete(`${path}/${encodeURIComponent(id)}`) },
    onSuccess: () => { void client.invalidateQueries({ queryKey: key }) },
  })
}
