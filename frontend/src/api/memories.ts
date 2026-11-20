import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { apiClient } from "@/api/client"

export type MemoryKind = "user" | "example"

export interface Memory {
  id: string
  kind: MemoryKind
  user_id: string | null
  username: string | null
  content: string
  source: "chat" | "flywheel"
  created_at: string
  expires_at: string | null
  expired: boolean
}

interface MemoryPage {
  items: Memory[]
  next_cursor: string | null
}

const adminPath = "/api/v1/memories"
const personalPath = "/v1/memories"
const adminKey = ["memories", "tenant"] as const
export const MEMORIES_KEY = ["memories"] as const
export const PERSONAL_MEMORIES_KEY = ["memories", "personal"] as const

export function useTenantMemories(kind?: MemoryKind) {
  return useInfiniteQuery({
    queryKey: [...adminKey, kind],
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page: MemoryPage) => page.next_cursor,
    queryFn: async ({ pageParam, signal }) => (await apiClient.get<MemoryPage>(adminPath, {
      params: { kind, limit: 50, cursor: pageParam }, signal,
    })).data,
  })
}

export function usePersonalMemories(enabled: boolean) {
  return useQuery({
    queryKey: PERSONAL_MEMORIES_KEY,
    enabled,
    queryFn: async ({ signal }) => (await apiClient.get<Memory[]>(personalPath, { signal })).data,
  })
}

export function useDeleteMemory(scope: "personal" | "tenant") {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async (id: string) => {
      const path = scope === "personal" ? personalPath : adminPath
      await apiClient.delete(`${path}/${encodeURIComponent(id)}`)
    },
    onSuccess: () => client.invalidateQueries({ queryKey: MEMORIES_KEY }),
  })
}

type MemorySkipReason = "pii_blocked" | "injection_detected"

interface MemoryConversion {
  created: number
  skipped: { item_id: string; reason: MemorySkipReason }[]
}

export function useConvertToMemory(datasetId: string) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async () => (await apiClient.post<MemoryConversion>(
      `/api/v1/flywheel/datasets/${encodeURIComponent(datasetId)}/to-memory`,
    )).data,
    onSuccess: () => client.invalidateQueries({ queryKey: adminKey }),
  })
}
