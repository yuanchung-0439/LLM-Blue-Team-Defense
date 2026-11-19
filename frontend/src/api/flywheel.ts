import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { apiClient, AUTH_TOKEN_KEY, UNAUTHORIZED_EVENT } from "@/api/client"
import type { RiskLevel } from "@/api/types"

export type CandidateStatus = "pending" | "accepted" | "rejected"
export type DatasetLabel = "attack" | "benign"
export type ExportFormat = "chat" | "classifier"

export interface Candidate {
  id: string
  review_task_id: string
  question: string
  answer: string
  label: DatasetLabel
  suggested_label: DatasetLabel
  risk_level: RiskLevel
  status: CandidateStatus
  created_at: string
  decided_by: string | null
  decided_at: string | null
}

interface CandidatePage {
  items: Candidate[]
  next_cursor: string | null
  counts: Record<CandidateStatus, number>
}

export type CandidateDecision =
  | { action: "accept"; question: string; answer: string; label: DatasetLabel }
  | { action: "reject"; question: null; answer: null; label: null }

export interface GoldenDataset {
  id: string
  version: number
  status: "draft" | "sealed"
  item_count: number
  attack_count: number
  benign_count: number
  created_at: string
  sealed_at: string | null
}

interface GoldenItem {
  id: string
  question: string
  answer: string
  label: DatasetLabel
  source_candidate_id: string
  created_at: string
}

const path = "/api/v1/flywheel"
const candidatesKey = ["flywheel", "candidates"] as const
const datasetsKey = ["flywheel", "datasets"] as const
const itemsKey = (id: string) => ["flywheel", "items", id] as const
const datasetPath = (id: string) => `${path}/datasets/${encodeURIComponent(id)}`

export function useCandidates(status: CandidateStatus) {
  return useInfiniteQuery({
    queryKey: [...candidatesKey, status],
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page: CandidatePage) => page.next_cursor,
    queryFn: async ({ pageParam, signal }) => (await apiClient.get<CandidatePage>(`${path}/candidates`, {
      params: { status, limit: 50, cursor: pageParam }, signal,
    })).data,
  })
}

export function useCandidateDecision() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async ({ id, decision }: { id: string; decision: CandidateDecision }) => {
      await apiClient.post(`${path}/candidates/${encodeURIComponent(id)}/decision`, decision)
    },
    onSuccess: async () => {
      await Promise.all([
        client.invalidateQueries({ queryKey: candidatesKey }),
        client.invalidateQueries({ queryKey: datasetsKey }),
        client.invalidateQueries({ queryKey: ["flywheel", "items"] }),
      ])
    },
    onError: () => { void client.invalidateQueries({ queryKey: candidatesKey }) },
  })
}

export function useGoldenDatasets() {
  return useQuery({
    queryKey: datasetsKey,
    queryFn: async ({ signal }) => (await apiClient.get<GoldenDataset[]>(`${path}/datasets`, { signal })).data,
  })
}

export function useGoldenItems(id: string, enabled: boolean) {
  return useQuery({
    queryKey: itemsKey(id),
    enabled,
    queryFn: async ({ signal }) => (await apiClient.get<GoldenItem[]>(`${datasetPath(id)}/items`, { signal })).data,
  })
}

export function useDeleteGoldenItem(id: string) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async (itemId: string) => {
      await apiClient.delete(`${datasetPath(id)}/items/${encodeURIComponent(itemId)}`)
    },
    onSuccess: async () => {
      await Promise.all([
        client.invalidateQueries({ queryKey: datasetsKey }),
        client.invalidateQueries({ queryKey: itemsKey(id) }),
      ])
    },
  })
}

export function useSealDataset(id: string) {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async () => (await apiClient.post<GoldenDataset>(`${datasetPath(id)}/seal`)).data,
    onSuccess: (sealed) => {
      client.setQueryData<GoldenDataset[]>(datasetsKey, (datasets) =>
        datasets?.map((dataset) => dataset.id === sealed.id ? sealed : dataset),
      )
      void client.invalidateQueries({ queryKey: datasetsKey })
    },
  })
}

export function useConvertToEval(id: string) {
  return useMutation({
    mutationFn: async () => (await apiClient.post<{ eval_dataset_id: string; samples: number }>(
      `${datasetPath(id)}/to-eval`,
    )).data,
  })
}

export function useExportDataset({ id, version }: GoldenDataset) {
  return useMutation({
    mutationFn: async (format: ExportFormat) => {
      const token = window.localStorage.getItem(AUTH_TOKEN_KEY)
      const base = (import.meta.env.VITE_API_BASE || "").replace(/\/$/, "")
      const response = await fetch(`${base}${datasetPath(id)}/export?format=${format}`, {
        headers: token ? { Authorization: `Bearer ${token}` } : {},
      })
      if (response.status === 401 && token && window.localStorage.getItem(AUTH_TOKEN_KEY) === token) {
        window.localStorage.removeItem(AUTH_TOKEN_KEY)
        window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT))
      }
      if (!response.ok) throw new Error("無法下載訓練檔")
      const filename = response.headers.get("Content-Disposition")?.match(/filename="([^"]+)"/i)?.[1]
      const url = URL.createObjectURL(await response.blob())
      const link = document.createElement("a")
      link.href = url
      link.download = filename ?? `golden-v${version}-${format}.jsonl`
      document.body.append(link)
      try {
        link.click()
      } finally {
        link.remove()
        window.setTimeout(() => URL.revokeObjectURL(url), 0)
      }
    },
  })
}
