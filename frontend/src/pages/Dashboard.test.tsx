import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { afterEach, describe, expect, it, vi } from "vitest"

import Dashboard from "@/pages/Dashboard"

const hooks = vi.hoisted(() => ({
  useReviewCounts: vi.fn(() => ({ data: { pending: 4, pending_high: 2 } })),
  useDashboardSummary: vi.fn(() => ({
    data: {
      total_requests: 80,
      blocked_requests: 10,
      block_rate: 0.125,
      average_latency_ms: 85,
      total_cost_usd: 0,
    },
  })),
  useDashboardTimeseries: vi.fn(() => ({ data: [], isError: false })),
  useDashboardByGuard: vi.fn(() => ({ data: [], isError: false })),
  useDashboardByCategory: vi.fn(() => ({ data: [], isError: false })),
  useDashboardTopUsers: vi.fn(() => ({ data: [], isError: false })),
}))

vi.mock("@/api/hooks", () => hooks)
vi.mock("@/hooks/useSSE", () => ({
  useSSE: () => ({ status: "open", error: null, close: vi.fn() }),
}))

afterEach(cleanup)

function renderDashboard() {
  return render(<MemoryRouter><Dashboard /></MemoryRouter>)
}

describe("監控儀表板", () => {
  it("顯示四項統計及其單位", () => {
    renderDashboard()

    expect(screen.getByText("80")).toBeInTheDocument()
    expect(screen.getByText("12.5%")).toBeInTheDocument()
    expect(screen.getByText("85 ms")).toBeInTheDocument()
    expect(screen.getByText("$0.00")).toBeInTheDocument()
  })

  it("待審卡片顯示總數與高風險數並連到待審佇列", () => {
    renderDashboard()
    const link = screen.getByRole("link", { name: /待審/ })
    expect(link).toHaveAttribute("href", "/review")
    expect(link).toHaveTextContent("目前待審")
    expect(link).toHaveTextContent("不受時間範圍影響")
    expect(link).toHaveTextContent("4")
    expect(link).toHaveTextContent("高風險 2")
  })

  it("切換範圍後更新所有查詢，並每 30 秒重抓攔截率", () => {
    renderDashboard()
    expect(hooks.useDashboardTimeseries).toHaveBeenLastCalledWith("blocked", "1h", "24h", 30_000)

    fireEvent.click(screen.getByRole("button", { name: "1h" }))
    expect(hooks.useDashboardSummary).toHaveBeenLastCalledWith("1h")
    expect(hooks.useDashboardTimeseries).toHaveBeenLastCalledWith("blocked", "5m", "1h", 30_000)

    fireEvent.click(screen.getByRole("button", { name: "7d" }))

    expect(hooks.useDashboardSummary).toHaveBeenLastCalledWith("7d")
    expect(hooks.useDashboardTimeseries).toHaveBeenLastCalledWith("blocked", "1d", "7d", 30_000)
    expect(hooks.useDashboardByGuard).toHaveBeenLastCalledWith("7d")
    expect(hooks.useDashboardByCategory).toHaveBeenLastCalledWith("7d")
    expect(hooks.useDashboardTopUsers).toHaveBeenLastCalledWith("7d", 10)
  })

  it("統計查詢失敗時顯示連線狀態", () => {
    hooks.useDashboardByGuard.mockReturnValueOnce({ data: [], isError: true })
    renderDashboard()

    expect(screen.getByText("統計資料：連線中斷，重試中")).toHaveAttribute("role", "status")
    expect(screen.getByText("12.5%")).toBeInTheDocument()
  })
})
