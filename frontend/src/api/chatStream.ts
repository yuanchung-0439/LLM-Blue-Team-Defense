import { EventStreamContentType, fetchEventSource } from "@microsoft/fetch-event-source"

import { UNAUTHORIZED_EVENT } from "@/api/client"
import type { ChatChunk, GuardSummary } from "@/api/types"
import { useAuthStore } from "@/stores/auth"

export interface ChatRequestBody {
  model?: string
  messages: { role: "user" | "assistant"; content: string }[]
  x_guard?: { session_id: string }
}

interface ChatStreamHandlers {
  onGuard: (summary: GuardSummary) => void
  onDelta: (text: string) => void
  onRefusal: (text: string, summary?: GuardSummary) => void
  onDone: (summary?: GuardSummary) => void
  onError: (error: unknown) => void
}

interface RateLimitResponse {
  x_guard?: GuardSummary
  choices?: {
    index: number
    finish_reason: string
    message: { refusal?: string; content?: string }
  }[]
}

export async function streamChat(
  body: ChatRequestBody,
  handlers: ChatStreamHandlers,
  signal: AbortSignal,
): Promise<void> {
  if (signal.aborted) return
  const token = useAuthStore.getState().token
  let summary: GuardSummary | undefined
  let refused = false
  let done = false

  function refuse(text?: string | null) {
    refused = true
    if (summary) summary = { ...summary, decision: "block" }
    handlers.onRefusal(text || "此請求因安全政策無法處理", summary)
  }

  function finish() {
    done = true
    handlers.onDone(summary)
  }

  try {
    await fetchEventSource(`${import.meta.env.VITE_API_BASE || ""}/v1/chat/completions`, {
      method: "POST",
      headers: {
        "Content-Type": "application/json",
        ...(token ? { Authorization: `Bearer ${token}` } : {}),
      },
      body: JSON.stringify({ ...body, stream: true }),
      signal,
      openWhenHidden: true,
      async onopen(response) {
        if (response.status === 401 && token === useAuthStore.getState().token) {
          window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT))
        }
        const contentType = response.headers.get("content-type")
        // 限流拒答使用相容的 JSON 格式，沒有串流片段。
        if (response.status === 429 && contentType?.startsWith("application/json")) {
          const payload = await response.clone().json() as RateLimitResponse
          if (signal.aborted) return
          const choice = payload.choices?.find((item) => item.index === 0)
          if (choice?.finish_reason === "content_filter") {
            summary = payload.x_guard
            if (summary) handlers.onGuard(summary)
            refuse(choice.message.refusal || choice.message.content)
            finish()
            return
          }
        }
        if (!response.ok || !contentType?.startsWith(EventStreamContentType)) {
          throw new Error(`聊天串流無法開啟（HTTP ${response.status}）`)
        }
      },
      onmessage({ data }) {
        if (signal.aborted || done || !data) return
        if (data.trim() === "[DONE]") {
          finish()
          return
        }

        const chunk = JSON.parse(data) as ChatChunk
        const choice = chunk.choices?.find((item) => item.index === 0)
        if (chunk.x_guard) {
          const final = choice
            ? choice.finish_reason === null && Object.keys(choice.delta).length === 0
            : summary !== undefined
          summary = refused ? { ...chunk.x_guard, decision: "block" } : chunk.x_guard
          // 首段用於輸入遮罩，最終摘要隨完成通知套用。
          if (!final) handlers.onGuard(summary)
        }

        if (!choice || refused) return
        if (choice.finish_reason === "content_filter") {
          refuse(choice.delta.refusal || choice.delta.content)
        } else if (choice.delta.content) {
          handlers.onDelta(choice.delta.content)
        }
      },
      onclose() {
        if (!done) throw new Error("聊天串流提前中斷")
      },
      onerror(error: unknown) {
        // 由使用者決定是否重送，避免重複發出同一筆請求。
        throw error
      },
    })
  } catch (error) {
    if (!signal.aborted && !done) handlers.onError(error)
  }
}
