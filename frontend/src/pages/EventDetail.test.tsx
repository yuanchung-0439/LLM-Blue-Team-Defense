import { cleanup, render, screen, within } from "@testing-library/react"
import { MemoryRouter, Route, Routes } from "react-router-dom"
import { afterEach, describe, expect, it, vi } from "vitest"

import type { RequestDetail } from "@/api/types"
import EventDetail from "@/pages/EventDetail"

const { useRequestDetail } = vi.hoisted(() => ({ useRequestDetail: vi.fn() }))
vi.mock("@/api/hooks", () => ({ useRequestDetail }))

const detail: RequestDetail = {
  id: "req-1",
  user_id: null,
  model: "ollama/breeze2:8b",
  decision: "block",
  blocked_stage: "dlp",
  attack_category: "TW_ID_NUMBER",
  risk_score: 0.9,
  latency_total_ms: 24,
  created_at: "2026-11-01T00:00:00Z",
  input_redacted: "身分證 <TW_ID_NUMBER>",
  output_redacted: "姓名為黃0明",
  guard_results: [
    {
      seq: 0, stage: "dlp", guard: "dlp.pii", direction: "input", action: "block",
      score: 0.9, reasons: ["TW_ID_NUMBER@4-14"],
      findings: [{ entity: "TW_ID_NUMBER", start: 4, end: 14, score: 0.9 }],
      latency_ms: 24, error: null,
    },
    {
      seq: 1, stage: "dlp", guard: "dlp.keyword", direction: "input", action: "allow",
      score: null, reasons: [], findings: [], latency_ms: 8, error: null,
    },
    {
      seq: 2, stage: "dlp", guard: "dlp.secrets", direction: "input", action: "allow",
      score: null, reasons: [], findings: [], latency_ms: 16, error: null,
    },
  ],
}

function renderDetail(id: string) {
  return render(
    <MemoryRouter initialEntries={[`/events/${id}?decision=block&page=2`]}>
      <Routes><Route path="/events/:requestId" element={<EventDetail />} /></Routes>
    </MemoryRouter>,
  )
}

describe("事件詳情", () => {
  afterEach(() => { cleanup(); vi.resetAllMocks() })

  it("翻譯檢索理由並保留其他理由", () => {
    useRequestDetail.mockReturnValue({ data: {
      ...detail,
      guard_results: [{
        ...detail.guard_results[0], guard: "retrieval.search", stage: "retrieval",
        reasons: ["retrieval_injection", "embedding_unavailable", "other_reason"],
      }],
    } })
    renderDetail(detail.id)

    expect(screen.getByText("檢索內容疑似注入")).toBeInTheDocument()
    expect(screen.getByText("向量服務無法使用")).toBeInTheDocument()
    expect(screen.getByText("other_reason")).toBeInTheDocument()
  })

  it("顯示遮罩後的內容、同起點的三條 DLP 時間條與 Guard 結果", () => {
    useRequestDetail.mockReturnValue({ data: detail })
    renderDetail(detail.id)

    expect(useRequestDetail).toHaveBeenCalledWith(detail.id)
    expect(screen.getByRole("link", { name: "返回事件調查" })).toHaveAttribute(
      "href", "/events?decision=block&page=2",
    )
    const input = screen.getByRole("region", { name: "遮罩後輸入" })
    expect(input).toHaveTextContent(detail.input_redacted!)
    const output = screen.getByRole("region", { name: "遮罩後輸出" })
    expect(output).toHaveTextContent(detail.output_redacted!)

    const chart = screen.getByRole("region", { name: "Guard 甘特圖" })
    for (const guard of detail.guard_results) {
      expect(within(chart).getByLabelText(`${guard.guard}：0 ms 起，耗時 ${guard.latency_ms} ms`))
        .toHaveStyle({ left: "0%" })
      expect(screen.getByRole("heading", { name: guard.guard })).toBeInTheDocument()
    }
    expect(screen.getByText("分數 0.90")).toBeInTheDocument()
    expect(screen.getByText("TW_ID_NUMBER@4-14")).toBeInTheDocument()
    expect(within(screen.getByRole("table", { name: "偵測結果" })).getByText("4–14"))
      .toBeInTheDocument()
  })

  it("API 回傳 404 時顯示找不到這筆請求", () => {
    useRequestDetail.mockReturnValue({ isError: true, error: { isAxiosError: true, response: { status: 404 } } })
    renderDetail("req-missing")

    expect(useRequestDetail).toHaveBeenCalledWith("req-missing")
    expect(screen.getByText("找不到這筆請求")).toBeInTheDocument()
  })
})
