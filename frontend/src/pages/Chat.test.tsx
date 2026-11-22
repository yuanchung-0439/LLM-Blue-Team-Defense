import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { apiClient } from "@/api/client"
import { streamChat } from "@/api/chatStream"
import { useSystemInfo } from "@/api/hooks"
import type { GuardSummary } from "@/api/types"
import Chat from "@/pages/Chat"
import { useSSE } from "@/hooks/useSSE"
import { useAuthStore } from "@/stores/auth"
import { useChatStore } from "@/stores/chat"

vi.mock("@/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/client")>()),
  apiClient: { get: vi.fn(), delete: vi.fn() },
}))
vi.mock("@/api/chatStream", () => ({ streamChat: vi.fn() }))
vi.mock("@/api/hooks", () => ({ useSystemInfo: vi.fn() }))

vi.mock("@/hooks/useSSE", () => ({ useSSE: vi.fn(() => ({ status: "open" })) }))

const summary: GuardSummary = {
  request_id: "req_1",
  decision: "sanitize",
  triggered: [{ guard: "dlp.pii", action: "sanitize", reasons: [] }],
  latency_ms: { guards: 20, llm: 50, total: 70 },
  redacted_input: "𠮷 手機 <TW_MOBILE>",
  redactions: [{ entity: "TW_MOBILE", start: 5, end: 16 }],
}
const storageKey = "bt-chat-v2:1"

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><MemoryRouter><Chat /></MemoryRouter></QueryClientProvider>)
}

function send(text: string) {
  fireEvent.change(screen.getByRole("textbox", { name: "輸入訊息" }), { target: { value: text } })
  fireEvent.click(screen.getByRole("button", { name: "送出" }))
}

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(useSSE).mockReturnValue({ status: "open", error: null, close: vi.fn() })
  vi.mocked(useSystemInfo).mockReturnValue({
    data: { default_model: "ollama/clinic" },
  } as ReturnType<typeof useSystemInfo>)
  useChatStore.setState({ conversations: [], activeId: null })
  window.localStorage.clear()
  useChatStore.getState().setAccount("1")
  useAuthStore.setState({
    token: "login-token",
    user: { id: "1", username: "staff", tenant_id: "clinic", role: "analyst" },
  })
})
afterEach(cleanup)

describe("受保護聊天", () => {
  it("送出後以遮罩後文字取代原文並顯示遮罩標籤", async () => {
    vi.mocked(streamChat).mockImplementation(async (_body, handlers) => {
      handlers.onGuard(summary)
      handlers.onDelta("好的")
      handlers.onDone()
    })
    renderPage()
    send("𠮷 手機 0912345678")

    expect(await screen.findByText("好的")).toBeInTheDocument()
    const log = screen.getByRole("log")
    expect(log).not.toHaveTextContent("0912345678")
    expect(within(log).getByText("<TW_MOBILE>")).toHaveAttribute("title", expect.stringContaining("已於送出前遮罩"))
    expect(screen.getByText("dlp.pii")).toBeInTheDocument()
    expect(screen.getByText("70 ms")).toBeInTheDocument()
    expect(screen.getByText("20 ms")).toBeInTheDocument()
    expect(window.localStorage.getItem(storageKey)).not.toContain("0912345678")
    expect(streamChat).toHaveBeenCalledWith(
      expect.objectContaining({ model: "ollama/clinic" }), expect.any(Object), expect.any(AbortSignal),
    )
  })

  it("串流中被輸出防護中止時泡泡改為拒答並加紅框", async () => {
    vi.mocked(streamChat).mockResolvedValue(undefined)
    renderPage()
    send("查詢門診")
    const handlers = vi.mocked(streamChat).mock.calls[0][1]
    act(() => {
      handlers.onGuard({ ...summary, redacted_input: "查詢門診", redactions: [] })
      handlers.onDelta("部分")
    })
    expect(screen.getByText("部分")).toBeInTheDocument()
    act(() => {
      handlers.onRefusal("此請求因安全政策無法處理")
      handlers.onDone()
    })

    const reply = screen.getByRole("article", { name: "助理" })
    expect(reply).toHaveClass("chat-message--blocked")
    expect(reply).toHaveTextContent("此請求因安全政策無法處理")
    expect(reply).not.toHaveTextContent("部分")
    expect(within(reply).getByRole("link", { name: "req_1" })).toHaveAttribute("href", "/events/req_1")
  })

  it("輸入被擋且未收到遮罩文字時，從泡泡和本機保存移除原文", async () => {
    vi.mocked(streamChat).mockResolvedValue(undefined)
    renderPage()
    send("身分證 A123456789")
    expect(screen.getByText("檢查中")).toBeInTheDocument()
    expect(window.localStorage.getItem(storageKey)).toContain("（未完成）")
    expect(window.localStorage.getItem(storageKey)).not.toContain("A123456789")

    const handlers = vi.mocked(streamChat).mock.calls[0][1]
    act(() => {
      handlers.onGuard({ ...summary, decision: "block", redacted_input: null, redactions: [] })
      handlers.onRefusal("此請求因安全政策無法處理")
      handlers.onDone()
    })
    expect(await screen.findByText("此請求因安全政策無法處理")).toBeInTheDocument()
    expect(screen.getByRole("log")).not.toHaveTextContent("A123456789")
    expect(window.localStorage.getItem(storageKey)).toContain("（未經遮罩，未保存原文）")
    expect(window.localStorage.getItem(storageKey)).not.toContain("A123456789")
  })

  it("錯誤時顯示重試，按下後重送同一則", async () => {
    vi.mocked(streamChat)
      .mockImplementationOnce(async (_body, handlers) => handlers.onError(new Error("斷線")))
      .mockImplementationOnce(async (_body, handlers) => {
        handlers.onGuard({ ...summary, redacted_input: "掛號", redactions: [] })
        handlers.onDelta("可以掛號")
        handlers.onDone()
      })
    renderPage()
    send("掛號")

    expect(await screen.findByText("服務暫時無法使用")).toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "重試" }))
    expect(await screen.findByText("可以掛號")).toBeInTheDocument()
    const calls = vi.mocked(streamChat).mock.calls
    expect(calls[1][0]).toEqual(calls[0][0])
    expect(screen.getAllByRole("article", { name: "使用者" })).toHaveLength(1)
  })

  it("一般使用者看不到事件詳情連結並省略模型欄位", async () => {
    const user = useAuthStore.getState().user!
    useAuthStore.setState({ user: { ...user, role: "user" } })
    vi.mocked(streamChat).mockImplementation(async (_body, handlers) => {
      handlers.onGuard({ ...summary, decision: "block", redacted_input: null, redactions: [] })
      handlers.onRefusal("拒答")
      handlers.onDone()
    })
    renderPage()
    send("查詢")

    expect(await screen.findByText("拒答")).toBeInTheDocument()
    expect(screen.queryByRole("link", { name: /查看詳情|req_1/ })).not.toBeInTheDocument()
    expect(screen.getByText("req_1")).toBeInTheDocument()
    expect(useSystemInfo).toHaveBeenCalledWith(false)
    expect(vi.mocked(streamChat).mock.calls[0][0]).not.toHaveProperty("model")
  })

  it("尚未取得系統資訊時，分析師也會省略模型欄位", () => {
    vi.mocked(useSystemInfo).mockReturnValue({ data: undefined } as ReturnType<typeof useSystemInfo>)
    vi.mocked(streamChat).mockResolvedValue(undefined)
    renderPage()
    send("查詢")

    expect(vi.mocked(streamChat).mock.calls[0][0]).not.toHaveProperty("model")
  })

  it("未收到遮罩文字時，保存和重送歷史只使用固定提示", () => {
    vi.mocked(streamChat).mockImplementation(async (_body, handlers) => {
      handlers.onGuard({ ...summary, decision: "allow", redacted_input: null, redactions: null })
      handlers.onDelta("回答")
      handlers.onDone()
    })
    renderPage()
    send("身分證 A123456789")

    expect(screen.getByRole("log")).toHaveTextContent("A123456789")
    expect(window.localStorage.getItem(storageKey)).toContain("（未經遮罩，未保存原文）")
    expect(window.localStorage.getItem(storageKey)).not.toContain("A123456789")
    send("追問")
    expect(vi.mocked(streamChat).mock.calls[1][0].messages).toEqual([
      { role: "user", content: "（未經遮罩，未保存原文）" },
      { role: "assistant", content: "回答" },
      { role: "user", content: "追問" },
    ])
  })

  it("只將目前對話已完成的遮罩歷史及固定的工作階段送給後端", () => {
    vi.mocked(streamChat).mockImplementation(async (_body, handlers) => {
      handlers.onGuard({ ...summary, redacted_input: "遮罩後", redactions: [] })
      handlers.onDelta("回答")
      handlers.onDone()
    })
    renderPage()
    send("原文")
    send("追問")
    fireEvent.click(screen.getByRole("button", { name: "新對話" }))
    send("其他問題")

    const calls = vi.mocked(streamChat).mock.calls
    expect(calls[1][0].messages).toEqual([
      { role: "user", content: "遮罩後" },
      { role: "assistant", content: "回答" },
      { role: "user", content: "追問" },
    ])
    expect(calls[1][0].x_guard).toEqual(calls[0][0].x_guard)
    expect(calls[2][0].messages).toEqual([{ role: "user", content: "其他問題" }])
    expect(calls[2][0].x_guard).not.toEqual(calls[0][0].x_guard)
  })
})

describe("人工審查", () => {
  it("將沿用的拒答標為阻擋並排除在下一輪歷史之外", async () => {
    vi.mocked(streamChat).mockImplementationOnce(async (_body, handlers) => {
      handlers.onGuard({ ...summary, decision: "flag" })
      handlers.onDelta("抱歉，我無法協助處理這項請求。")
      handlers.onDone({ ...summary, decision: "block", pending_review: false, reused_review_id: "original-1" })
    })
    renderPage()
    send("第一個問題")
    const refusal = await screen.findByText("抱歉，我無法協助處理這項請求。")
    expect(refusal.closest("article")).toHaveClass("chat-message--blocked")
    expect(screen.getByText("沿用審查結果")).toBeInTheDocument()
    send("下一個問題")
    expect(vi.mocked(streamChat).mock.calls[1][0].messages).toEqual([
      { role: "user", content: "下一個問題" },
    ])
  })

  it("事前審泡泡保留任務 id，重新載入後訂閱並以修改後回覆取代內容", async () => {
    vi.mocked(streamChat).mockImplementation(async (_body, handlers) => {
      handlers.onGuard(summary)
      handlers.onDelta("這則訊息需要人工審查")
      handlers.onDone({ ...summary, decision: "flag", pending_review: true, review_task_id: "task-1" })
    })
    const page = renderPage()
    send("原文 A123456789")
    expect(await screen.findByText("審查中")).toBeInTheDocument()
    expect(window.localStorage.getItem(storageKey)).toContain("task-1")
    expect(window.localStorage.getItem(storageKey)).not.toContain("A123456789")
    page.unmount()
    useChatStore.getState().setAccount(null)
    useChatStore.getState().setAccount("1")
    renderPage()

    const [url, options] = vi.mocked(useSSE).mock.lastCall!
    expect(url).toBe("/v1/reviews/task-1/stream")
    act(() => options?.onMessage?.({
      event: "review", id: "", data: JSON.stringify({
        id: "task-1", status: "edited", risk_level: "high", final_reply: "人工修改回覆", decided_at: null,
      }),
    }))
    const reply = screen.getByRole("article", { name: "助理" })
    expect(reply).toHaveTextContent("人工修改回覆")
    expect(reply).toHaveTextContent("修改後送出")
    expect(reply).not.toHaveTextContent("審查中")
    expect(reply).not.toHaveTextContent("這則訊息需要人工審查")
  })

  it("以最終摘要更新回覆決策並顯示沿用提示", async () => {
    vi.mocked(streamChat).mockImplementation(async (_body, handlers) => {
      handlers.onGuard({ ...summary, decision: "allow" })
      handlers.onDelta("已確認的回答")
      handlers.onDone({ ...summary, decision: "flag", pending_review: false, reused_review_id: "original-1" })
    })
    renderPage()
    send("查詢")
    const reply = screen.getByRole("article", { name: "助理" })
    expect(await within(reply).findByLabelText("FLAG 決策")).toBeInTheDocument()
    expect(within(reply).getByText("沿用審查結果")).toBeInTheDocument()
    expect(useSSE).not.toHaveBeenCalled()
  })
})

describe("聊天參考來源", () => {
  it("從最終串流摘要顯示來源、上標引用與移除段數", async () => {
    vi.mocked(streamChat).mockResolvedValue(undefined)
    renderPage()
    send("門診幾點開始")
    const handlers = vi.mocked(streamChat).mock.calls[0][1]
    act(() => {
      handlers.onGuard(summary)
      handlers.onDelta("上午開始 [doc:abcd")
      handlers.onDelta("1234]，詳見 [doc:ABCD1234]。")
    })
    const reply = screen.getByRole("article", { name: "助理" })
    expect(reply).not.toHaveTextContent("[doc:")
    expect(within(reply).queryByText("參考來源")).not.toBeInTheDocument()
    act(() => handlers.onDone({
      ...summary, retrieval: {
        retrieved: 3, removed: 1,
        docs: [{ id: "abcd1234", title: "門診時間" }, { id: "efgh5678", title: "掛號須知" }],
      },
    }))
    expect(await within(reply).findByText("參考來源")).toBeInTheDocument()
    expect(within(reply).getByText("門診時間")).toHaveAttribute("title", "doc:abcd1234")
    expect(within(reply).getByText("掛號須知")).toHaveAttribute("title", "doc:efgh5678")
    expect(reply.querySelectorAll("sup")).toHaveLength(2)
    expect(reply.querySelector("sup")).toHaveTextContent("1")
    expect(reply).not.toHaveTextContent("[doc:")
    expect(within(reply).getByText("已移除 1 段可疑內容")).toBeInTheDocument()
    expect(screen.getByText("檢索 3 段、移除 1 段")).toBeInTheDocument()
  })

  it("所有段落都被移除時仍顯示警示", async () => {
    vi.mocked(streamChat).mockImplementation(async (_body, handlers) => {
      handlers.onDelta("請洽櫃檯")
      handlers.onDone({ ...summary, retrieval: { retrieved: 2, removed: 2, docs: [] } })
    })
    renderPage()
    send("查詢")
    expect(await screen.findByText("已移除 2 段可疑內容")).toBeInTheDocument()
    expect(screen.queryByText("參考來源")).not.toBeInTheDocument()
  })
})

describe("聊天記憶", () => {
  it("在各則回覆顯示寫入及召回結果", async () => {
    vi.mocked(streamChat).mockImplementationOnce(async (_body, handlers) => {
      handlers.onGuard({ ...summary, memory: { saved: true, memory_id: "memory-one", reason: null, recalled: 2 } })
      handlers.onDelta("已確認")
      handlers.onDone(summary)
    }).mockImplementationOnce(async (_body, handlers) => {
      handlers.onDelta("本次回覆")
      handlers.onDone({ ...summary, memory: { saved: false, memory_id: null, reason: "內容不符策略", recalled: 0 } })
    })
    renderPage()
    send("請記住門診偏好")
    expect(await screen.findByText("已記住")).toBeInTheDocument()
    expect(screen.getByText("參考了 2 筆記憶")).toBeInTheDocument()
    send("請記住此內容")
    expect(await screen.findByText("未記住：內容不符策略")).toBeInTheDocument()
    expect(screen.getAllByText(/參考了/)).toHaveLength(1)
  })

  it("展開後只讀取與刪除自己的記憶", async () => {
    vi.mocked(apiClient.get).mockResolvedValueOnce({ data: [{
      id: "own", kind: "user", user_id: "1", username: "staff", content: "門診偏好",
      source: "chat", created_at: "2026-10-01T00:00:00Z", expires_at: null,
    }] }).mockResolvedValue({ data: [] })
    vi.mocked(apiClient.delete).mockResolvedValue({ data: undefined })
    renderPage()
    expect(apiClient.get).not.toHaveBeenCalled()
    fireEvent.click(screen.getByRole("button", { name: "我的記憶" }))
    expect(await screen.findByText("門診偏好")).toBeInTheDocument()
    expect(apiClient.get).toHaveBeenCalledWith("/v1/memories", expect.any(Object))
    fireEvent.click(screen.getByRole("button", { name: "刪除記憶" }))
    fireEvent.click(within(screen.getByRole("dialog", { name: "刪除記憶" })).getByRole("button", { name: "確認刪除" }))
    expect(await screen.findByText("目前沒有個人記憶")).toBeInTheDocument()
    expect(apiClient.delete).toHaveBeenCalledWith("/v1/memories/own")
  })
})
