import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { apiClient } from "@/api/client"
import type { GuardResultResponse, ReviewDecision, ReviewTask } from "@/api/types"
import { useSSE } from "@/hooks/useSSE"
import Review from "@/pages/Review"

vi.mock("@/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/client")>()),
  apiClient: { get: vi.fn(), post: vi.fn() },
}))
vi.mock("@/hooks/useSSE", () => ({ useSSE: vi.fn(() => ({ status: "open" })) }))

function task(id: string, risk_level: ReviewTask["risk_level"], day: string): ReviewTask {
  return {
    id, request_id: id, tenant_id: "院區", user_id: id, username: id, risk_level,
    mode: risk_level === "high" ? "hold" : "post", status: "pending", reasons: [],
    triggered: [{ guard: "output.leak", action: "flag" }],
    user_message: "手機 <TW_MOBILE>", draft_reply: "草稿內容", suggested_action: "approve",
    final_reply: null, reviewer: null, comment: null, reused_from: null,
    created_at: `2026-10-${day}T00:00:00Z`, decided_at: null,
  }
}

const first = task("第一筆", "high", "02")
const second = task("第二筆", "high", "03")
const third = task("第三筆", "medium", "01")
const reused = {
  ...task("沿用任務", "medium", "04"), status: "reused" as const, reused_from: first.id,
  final_reply: "先前確認的回覆", reviewer: "審查員", comment: "備註內容", decided_at: first.created_at,
}
let rows: ReviewTask[]
let results: GuardResultResponse[]

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><MemoryRouter><Review /></MemoryRouter></QueryClientProvider>)
}

function list() {
  return within(screen.getByRole("list", { name: "審查任務" }))
}

function press(key: string, target: Element | Window = window) {
  fireEvent.keyDown(target, { key })
}

beforeEach(() => {
  vi.clearAllMocks()
  rows = [third, second, first, reused]
  results = []
  vi.mocked(apiClient.get).mockImplementation(async (url, options) => {
    if (url !== "/api/v1/review-tasks") {
      const item = rows.find(({ id }) => id === decodeURIComponent(url.split("/").at(-1)!))
      return { data: { ...item, guard_results: results } }
    }
    const { status, risk_level } = (options?.params ?? {}) as { status?: string; risk_level?: string }
    return { data: {
      items: rows.filter((item) => (!status || item.status === status) && (!risk_level || item.risk_level === risk_level)),
      next_cursor: null,
      counts: {
        pending: rows.filter((item) => item.status === "pending").length,
        pending_high: rows.filter((item) => item.status === "pending" && item.risk_level === "high").length,
      },
    } }
  })
  vi.mocked(apiClient.post).mockImplementation(async (url, body) => {
    const id = decodeURIComponent(url.split("/").at(-2)!)
    const status = ({ approve: "approved", edit: "edited", reject: "rejected" } as const)[(body as ReviewDecision).action]
    rows = rows.map((item) => item.id === id ? { ...item, status } : item)
    return { data: rows.find((item) => item.id === id) }
  })
})
afterEach(cleanup)

describe("待審佇列", () => {
  it("依風險及建立時間排序，並可依狀態與風險篩選", async () => {
    renderPage()
    await screen.findByRole("button", { name: /第一筆/ })
    expect(list().getAllByRole("button").map((button) => button.textContent)).toEqual([
      expect.stringContaining("第一筆"), expect.stringContaining("第二筆"), expect.stringContaining("第三筆"),
    ])
    expect(await screen.findByText("<TW_MOBILE>")).toHaveAttribute("title")
    fireEvent.change(screen.getByLabelText("風險"), { target: { value: "medium" } })
    await waitFor(() => expect(list().getAllByRole("button")).toHaveLength(1))
    expect(list().getByRole("button", { name: /第三筆/ })).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText("狀態"), { target: { value: "processed" } })
    expect(await list().findByRole("button", { name: /沿用任務/ })).toBeInTheDocument()
    expect(await screen.findByText("先前確認的回覆")).toBeInTheDocument()
    fireEvent.click(screen.getByRole("link", { name: /沿用審查結果 #第一筆/ }))
    expect(await screen.findByRole("button", { name: /放行/ })).toBeInTheDocument()
  })

  it("支援 J/K、T、E、R，編輯時停用快捷鍵，決定後跳至下一筆", async () => {
    renderPage()
    await screen.findByRole("button", { name: /放行/ })
    press("j")
    expect(list().getByRole("button", { name: /第二筆/ })).toHaveAttribute("aria-current", "true")
    press("k")
    expect(list().getByRole("button", { name: /第一筆/ })).toHaveAttribute("aria-current", "true")
    await screen.findByRole("button", { name: /放行/ })
    press("t")
    await waitFor(() => expect(list().getByRole("button", { name: /第二筆/ })).toHaveAttribute("aria-current", "true"))
    expect(apiClient.post).toHaveBeenNthCalledWith(1, expect.stringContaining(encodeURIComponent(first.id)), expect.objectContaining({ action: "approve" }))

    await screen.findByRole("button", { name: /修改/ })
    press("e")
    const reply = screen.getByRole("textbox", { name: "修改回覆" })
    expect(reply).toHaveValue("草稿內容")
    reply.focus()
    for (const key of ["t", "e", "r", "j", "k"]) press(key, reply)
    expect(apiClient.post).toHaveBeenCalledTimes(1)
    expect(list().getByRole("button", { name: /第二筆/ })).toHaveAttribute("aria-current", "true")
    fireEvent.change(reply, { target: { value: "修改後內容" } })
    fireEvent.click(screen.getByRole("button", { name: "送出修改" }))
    await waitFor(() => expect(list().getByRole("button", { name: /第三筆/ })).toHaveAttribute("aria-current", "true"))
    expect(apiClient.post).toHaveBeenNthCalledWith(2, expect.stringContaining(encodeURIComponent(second.id)), expect.objectContaining({ action: "edit", reply: "修改後內容" }))

    await screen.findByRole("button", { name: /拒答/ })
    press("r")
    await waitFor(() => expect(apiClient.post).toHaveBeenNthCalledWith(3, expect.stringContaining(encodeURIComponent(third.id)), expect.objectContaining({ action: "reject" })))
    expect(await screen.findByText("沒有符合條件的任務")).toBeInTheDocument()
  })

  it("以中文顯示輸出引用的 Guard 理由", async () => {
    results = [{
      seq: 1, stage: "output", guard: "output.citation", direction: "output", action: "flag",
      latency_ms: 12, score: null, reasons: ["citation_unknown"], findings: [], error: null,
    }]
    renderPage()
    expect(await screen.findByText("引用不存在的來源")).toBeInTheDocument()
  })

  it("任務先建立時，詳情會補上稍後寫入的 Guard 判斷", async () => {
    rows = [{ ...first, created_at: new Date().toISOString() }]
    renderPage()
    await screen.findByRole("button", { name: /放行/ })

    results = [{
      seq: 1, stage: "output", guard: "output.leak", direction: "output", action: "flag",
      latency_ms: 12, score: 0.9, reasons: ["輸出含敏感內容"], findings: [], error: null,
    }]
    expect(await screen.findByText("輸出含敏感內容", {}, { timeout: 2000 })).toBeInTheDocument()
  })

  it("收到管理端事件後更新任務列表並標示新任務", async () => {
    renderPage()
    await screen.findByRole("button", { name: /第一筆/ })
    const incoming = task("即時任務", "high", "01")
    rows.push(incoming)
    const [, options] = vi.mocked(useSSE).mock.lastCall!
    options?.onMessage?.({ event: "review_created", data: JSON.stringify(incoming), id: "" })
    expect(await screen.findByRole("button", { name: /即時任務/ })).toHaveClass("review-row--new")
    rows = rows.map((item) => item.id === incoming.id ? { ...item, status: "approved" } : item)
    options?.onMessage?.({ event: "review_decided", data: JSON.stringify(rows.at(-1)), id: "" })
    await waitFor(() => expect(screen.queryByRole("button", { name: /即時任務/ })).not.toBeInTheDocument())
  })
})
