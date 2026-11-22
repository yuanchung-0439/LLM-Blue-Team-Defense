import { useInfiniteQuery, useMutation, useQuery, useQueryClient } from "@tanstack/react-query"

import { apiClient } from "@/api/client"
import type { Role } from "@/api/types"

export type DocumentStatus = "processing" | "ready" | "quarantined" | "failed"
type DocumentSource = "seed" | "manual" | "upload"

export interface DocumentInput {
  title: string
  content: string
  source: DocumentSource
  filename: string | null
  acl_roles: Role[] | null
  tags: string[]
}

export interface KnowledgeDocument extends Omit<DocumentInput, "content"> {
  id: string
  status: DocumentStatus
  trust_score: number
  chunk_count: number
  flagged_chunks: number
  created_by: string | null
  created_at: string
  released_by: string | null
  released_at: string | null
  error: string | null
}

export interface DocumentChunk {
  id: string
  index: number
  content: string
  injection_score: number
  flagged: boolean
  pii_masked: number
  spans: { start: number; end: number; kind: "injection" }[]
}

interface DocumentDetail extends KnowledgeDocument {
  chunks: DocumentChunk[]
}

interface DocumentPage {
  items: KnowledgeDocument[]
  next_cursor: string | null
  counts: Record<DocumentStatus, number>
}

export type DocumentAction = "release" | "quarantine" | "delete"

const path = "/api/v1/knowledge/documents"
const documentPath = (id: string) => `${path}/${encodeURIComponent(id)}`
export const DOCUMENTS_KEY = ["knowledge", "documents"] as const
export const documentKey = (id: string) => ["knowledge", "detail", id] as const

export function useDocuments(status?: DocumentStatus) {
  return useInfiniteQuery({
    queryKey: [...DOCUMENTS_KEY, status],
    initialPageParam: undefined as string | undefined,
    getNextPageParam: (page: DocumentPage) => page.next_cursor,
    queryFn: async ({ pageParam, signal }) => (await apiClient.get<DocumentPage>(path, {
      params: { status, limit: 50, cursor: pageParam }, signal,
    })).data,
  })
}

export async function getDocument(id: string, signal: AbortSignal) {
  return (await apiClient.get<DocumentDetail>(documentPath(id), { signal })).data
}

export function useDocument(id: string | null) {
  return useQuery({
    queryKey: documentKey(id ?? ""),
    enabled: id !== null,
    queryFn: ({ signal }) => getDocument(id!, signal),
  })
}

export function useUploadDocument() {
  return useMutation({
    gcTime: 0,
    mutationFn: async (body: DocumentInput) => (await apiClient.post<KnowledgeDocument>(path, body)).data,
  })
}

export function useDocumentAction() {
  const client = useQueryClient()
  return useMutation({
    mutationFn: async ({ id, action }: { id: string; action: DocumentAction }) => {
      if (action === "delete") {
        await apiClient.delete(documentPath(id))
        return
      }
      return (await apiClient.post<KnowledgeDocument>(`${documentPath(id)}/${action}`)).data
    },
    onSuccess: (updated, { id }) => {
      if (updated) {
        client.setQueryData<DocumentDetail>(documentKey(id), (detail) =>
          detail && { ...detail, ...updated },
        )
      }
      void client.invalidateQueries({ queryKey: DOCUMENTS_KEY })
    },
  })
}
