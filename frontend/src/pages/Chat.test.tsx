import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { streamChat } from "@/api/chatStream"
import { useSystemInfo } from "@/api/hooks"
import type { GuardSummary } from "@/api/types"
import Chat from "@/pages/Chat"
import { useAuthStore } from "@/stores/auth"
import { useChatStore } from "@/stores/chat"

vi.mock("@/api/chatStream", () => ({ streamChat: vi.fn() }))
vi.mock("@/api/hooks", () => ({ useSystemInfo: vi.fn() }))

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
  return render(<MemoryRouter><Chat /></MemoryRouter>)
}

function send(text: string) {
  fireEvent.change(screen.getByRole("textbox", { name: "輸入訊息" }), { target: { value: text } })
  fireEvent.click(screen.getByRole("button", { name: "送出" }))
}

beforeEach(() => {
  vi.resetAllMocks()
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
