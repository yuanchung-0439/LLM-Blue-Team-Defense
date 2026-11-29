import { useInfiniteQuery, useQuery } from "@tanstack/react-query"

import { apiClient } from "@/api/client"
import type { AuditLogFacets, AuditLogFilters, AuditLogPage } from "@/api/types"

const path = "/api/v1/audit-logs"

export function useAuditLogs(filters: AuditLogFilters) {
  return useInfiniteQuery({
    queryKey: ["audit-logs", "list", filters],
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page: AuditLogPage) => page.next_cursor,
    queryFn: async ({ pageParam, signal }) => (await apiClient.get<AuditLogPage>(path, {
      params: { ...filters, cursor: pageParam }, signal,
    })).data,
  })
}

export function useAuditLogFacets() {
  return useQuery({
    queryKey: ["audit-logs", "facets"],
    queryFn: async ({ signal }) => (await apiClient.get<AuditLogFacets>(`${path}/facets`, { signal })).data,
  })
}
