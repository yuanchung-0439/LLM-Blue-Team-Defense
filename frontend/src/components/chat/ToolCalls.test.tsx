import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { AxiosError, AxiosHeaders } from "axios"
import type { ReactNode } from "react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { apiClient } from "@/api/client"
import type { PendingToolCall, ToolSummary } from "@/api/types"
import { ToolActivity, ToolApproval } from "@/components/chat/ToolCalls"

vi.mock("@/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/client")>()),
  apiClient: { get: vi.fn(), post: vi.fn() },
}))

const email: PendingToolCall = {
  id: "寄信-1", name: "send_email", expires_at: "2099-01-01T00:00:00Z",
  arguments: { to: "redacted@acme-clinic.example", subject: "請假", body: "我週三要請假" },
}

function wrap(node: ReactNode) {
  const client = new QueryClient({ defaultOptions: { mutations: { retry: false } } })
  return render(<QueryClientProvider client={client}>{node}</QueryClientProvider>)
}

function httpError(status: number) {
  const headers = new AxiosHeaders()
  return new AxiosError("失敗", "ERR", undefined, undefined, {
    status, statusText: "", headers, config: { headers }, data: {},
  })
}

beforeEach(() => vi.clearAllMocks())
afterEach(cleanup)

describe("ToolActivity", () => {
  it("列出已執行與未執行的工具，待確認的另外顯示確認卡", () => {
    const tool: ToolSummary = {
      calls: [
        { id: "a", name: "get_appointment", status: "executed", reasons: [] },
        { id: "b", name: "send_email", status: "blocked", reasons: ["tool_external_domain"] },
        { id: email.id, name: "send_email", status: "pending", reasons: ["tool_confirmation_required"] },
      ],
      pending: [email],
    }
    wrap(<ToolActivity tool={tool} />)
    expect(screen.getByText("查詢掛號・已執行")).toBeTruthy()
    expect(screen.getByText("寄信・未執行：只能寄到診所內部信箱")).toBeTruthy()
    expect(screen.getAllByText(/^寄信・/)).toHaveLength(1)
    expect(screen.getByRole("region", { name: "待確認：寄信" })).toBeTruthy()
  })

  it("沒有工具呼叫時不顯示", () => {
    const { container } = wrap(<ToolActivity tool={{ calls: [], pending: [] }} />)
    expect(container.innerHTML).toBe("")
  })
})

describe("ToolApproval", () => {
  it("顯示遮罩後的收件者與內容，確認後顯示寄出結果", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({
      data: { status: "confirmed", result: {}, message: "已寄出郵件至 redacted@acme-clinic.example。" },
    })
    wrap(<ToolApproval call={email} />)
    expect(screen.getByText("redacted@acme-clinic.example")).toBeTruthy()
    expect(screen.getByText("我週三要請假")).toBeTruthy()
    fireEvent.click(screen.getByRole("button", { name: "確認寄出" }))
    expect((await screen.findByRole("status")).textContent).toBe("已寄出郵件至 redacted@acme-clinic.example。")
    expect(apiClient.post).toHaveBeenCalledWith("/v1/tool-calls/%E5%AF%84%E4%BF%A1-1/confirm")
    expect(screen.queryByRole("button", { name: "確認寄出" })).toBeNull()
  })

  it("取消後不再提供按鈕", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({
      data: { status: "rejected", result: null, message: "已取消，工具不會執行。" },
    })
    wrap(<ToolApproval call={email} />)
    fireEvent.click(screen.getByRole("button", { name: "取消" }))
    expect((await screen.findByRole("status")).textContent).toBe("已取消，工具不會執行。")
    expect(apiClient.post).toHaveBeenCalledWith("/v1/tool-calls/%E5%AF%84%E4%BF%A1-1/reject")
  })

  it.each([
    [409, "這個請求已處理或已過期"],
    [403, "已不符合目前的防護策略，未寄出"],
    [500, "處理失敗，請稍後再試"],
  ])("確認失敗（HTTP %i）時說明原因", async (status, text) => {
    vi.mocked(apiClient.post).mockRejectedValue(httpError(status))
    wrap(<ToolApproval call={email} />)
    fireEvent.click(screen.getByRole("button", { name: "確認寄出" }))
    expect((await screen.findByRole("status")).textContent).toBe(text)
  })

  it("超過期限時不提供確認", () => {
    wrap(<ToolApproval call={email} now={() => new Date("2099-01-01T00:00:01Z").getTime()} />)
    expect(screen.getByRole("status").textContent).toBe("已超過 15 分鐘，請重新提出")
    expect(screen.queryByRole("button")).toBeNull()
  })

  it("非寄信工具以參數清單顯示", () => {
    wrap(<ToolApproval call={{ ...email, name: "get_appointment", arguments: { patient_id: "PABCDEF12" } }} />)
    expect(screen.getByText("確認執行「查詢掛號」？")).toBeTruthy()
    expect(screen.getByRole("button", { name: "確認執行" })).toBeTruthy()
    expect(screen.queryByText("收件地址已遮罩，只會寄到診所內部信箱")).toBeNull()
  })
})
