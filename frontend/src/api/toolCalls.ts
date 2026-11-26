import { useMutation } from "@tanstack/react-query"

import { apiClient } from "@/api/client"

export type ToolDecisionAction = "confirm" | "reject"

export interface ToolDecision {
  status: "confirmed" | "rejected"
  result: Record<string, unknown> | null
  message: string
}

export function useDecideToolCall() {
  return useMutation({
    mutationFn: async ({ id, action }: { id: string; action: ToolDecisionAction }) => (
      await apiClient.post<ToolDecision>(`/v1/tool-calls/${encodeURIComponent(id)}/${action}`)
    ).data,
  })
}
