import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { streamChat } from "@/api/chatStream"
import type { GuardSummary } from "@/api/types"
import { useAuthStore } from "@/stores/auth"

const body = {
  model: "ollama/breeze2:8b",
  messages: [{ role: "user" as const, content: "門診時間" }],
  x_guard: { session_id: "session-1" },
}
const summary: GuardSummary = {
  request_id: "req_1",
  decision: "allow",
  triggered: [],
  latency_ms: { guards: 15, llm: 0, total: 15 },
  redacted_input: "門診時間",
  redactions: [],
}

function mockStream(...chunks: unknown[]) {
  const data = chunks.map((chunk) => `data: ${chunk === "[DONE]" ? chunk : JSON.stringify(chunk)}\n\n`).join("")
  return vi.spyOn(window, "fetch").mockResolvedValue(
    new Response(data, { headers: { "content-type": "text/event-stream" } }),
  )
}

function recordEvents() {
  const events: unknown[][] = []
  return {
    events,
    handlers: {
      onGuard: (guard: GuardSummary) => events.push(["guard", guard]),
      onDelta: (text: string) => events.push(["delta", text]),
      onRefusal: (text: string, guard?: GuardSummary) => events.push(["refusal", text, guard]),
      onDone: (guard?: GuardSummary) => events.push(["done", guard]),
      onError: (error: unknown) => events.push(["error", error]),
    },
  }
}

beforeEach(() => useAuthStore.setState({ token: "login-token" }))
afterEach(() => {
  vi.restoreAllMocks()
  useAuthStore.setState({ token: null })
})

describe("streamChat", () => {
  it("使用登入權杖送出串流請求，依序處理防護摘要、片段、拒答與結束", async () => {
    const fetch = mockStream(
      { x_guard: summary, choices: [{ index: 0, delta: { role: "assistant" } }] },
      { choices: [{ index: 0, delta: { content: "部分" } }] },
      { choices: [{ index: 0, delta: { content: "拒答", refusal: "拒答" }, finish_reason: "content_filter" }] },
      "[DONE]",
    )
    const { events, handlers } = recordEvents()

    await streamChat(body, handlers, new AbortController().signal)

    expect(fetch).toHaveBeenCalledTimes(1)
    expect(fetch).toHaveBeenCalledWith("/v1/chat/completions", expect.objectContaining({
      method: "POST",
      headers: expect.objectContaining({ Authorization: "Bearer login-token" }),
      body: JSON.stringify({ ...body, stream: true }),
    }))
    const blocked = { ...summary, decision: "block" }
    expect(events).toEqual([["guard", summary], ["delta", "部分"], ["refusal", "拒答", blocked], ["done", blocked]])
  })

  it("在結束時套用空 delta 的最終審查摘要", async () => {
    const final = { ...summary, decision: "flag", pending_review: true, review_task_id: "task-1" }
    mockStream(
      { x_guard: summary, choices: [{ index: 0, delta: { role: "assistant" } }] },
      { choices: [{ index: 0, delta: { content: "審查後提供答覆" }, finish_reason: "stop" }] },
      { x_guard: final, choices: [{ index: 0, delta: {}, finish_reason: null }] },
      "[DONE]",
    )
    const { events, handlers } = recordEvents()
    await streamChat(body, handlers, new AbortController().signal)
    expect(events).toEqual([["guard", summary], ["delta", "審查後提供答覆"], ["done", final]])
  })

  it("回報意外斷線且不自動重送", async () => {
    const fetch = mockStream({ x_guard: summary, choices: [] })
    const { events, handlers } = recordEvents()

    await streamChat(body, handlers, new AbortController().signal)

    expect(fetch).toHaveBeenCalledTimes(1)
    expect(events).toEqual([["guard", summary], ["error", expect.any(Error)]])
  })

  it("將閘道的限流拒答視為已阻擋", async () => {
    const blocked: GuardSummary = { ...summary, decision: "block", redacted_input: null }
    const fetch = vi.spyOn(window, "fetch").mockResolvedValue(
      new Response(JSON.stringify({
        x_guard: blocked,
        choices: [{ index: 0, message: { refusal: "目前請求過多" }, finish_reason: "content_filter" }],
      }), { status: 429, headers: { "content-type": "application/json" } }),
    )
    const { events, handlers } = recordEvents()

    await streamChat(body, handlers, new AbortController().signal)

    expect(fetch).toHaveBeenCalledTimes(1)
    expect(events).toEqual([["guard", blocked], ["refusal", "目前請求過多", blocked], ["done", blocked]])
  })

  it("已取消的請求不會送出", async () => {
    const fetch = mockStream("[DONE]")
    const { events, handlers } = recordEvents()
    const controller = new AbortController()
    controller.abort()

    await streamChat(body, handlers, controller.signal)

    expect(fetch).not.toHaveBeenCalled()
    expect(events).toEqual([])
  })
})
