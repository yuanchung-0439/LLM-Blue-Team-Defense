import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { MemoryRouter, useLocation } from "react-router-dom"
import { afterEach, describe, expect, it, vi } from "vitest"

import type { Page, RequestSummary } from "@/api/types"
import Events from "@/pages/Events"

const { useEvents } = vi.hoisted(() => ({ useEvents: vi.fn() }))
vi.mock("@/api/hooks", () => ({ useEvents }))

const page: Page<RequestSummary> = {
  items: [{
    id: "req-1",
    user_id: null,
    model: "ollama/breeze2:8b",
    decision: "block",
    blocked_stage: "dlp",
    attack_category: "TW_ID_NUMBER",
    risk_score: 0.9,
    latency_total_ms: 24,
    created_at: "2026-11-01T00:00:00Z",
  }],
  total: 120,
  page: 2,
  page_size: 50,
}

function LocationSearch() {
  return <output aria-label="目前查詢">{useLocation().search}</output>
}

function renderEvents(search: string) {
  return render(
    <MemoryRouter initialEntries={[`/events${search}`]}>
      <Events />
      <LocationSearch />
    </MemoryRouter>,
  )
}

describe("事件調查", () => {
  afterEach(() => { cleanup(); vi.resetAllMocks() })

  it("讀取網址中的決策與頁碼，換頁時保留篩選條件", () => {
    useEvents.mockReturnValue({ data: page })
    renderEvents("?decision=block&page=2")

    expect(useEvents).toHaveBeenLastCalledWith({ decision: "block", page: 2 })
    expect(screen.getByLabelText("決策")).toHaveValue("block")
    expect(screen.getByRole("link", { name: "req-1" })).toHaveAttribute(
      "href", "/events/req-1?decision=block&page=2",
    )
    fireEvent.click(screen.getByRole("button", { name: "下一頁" }))
    expect(screen.getByLabelText("目前查詢")).toHaveTextContent("?decision=block&page=3")
    expect(useEvents).toHaveBeenLastCalledWith({ decision: "block", page: 3 })
  })

  it("套用時間、觸發層、類別與使用者篩選時回到第一頁", () => {
    useEvents.mockReturnValue({ data: page })
    renderEvents("?decision=block&page=2")

    const since = "2026-11-01T09:30"
    const until = "2026-11-01T10:30"
    const userId = "aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee"
    fireEvent.change(screen.getByLabelText("開始時間"), { target: { value: since } })
    fireEvent.change(screen.getByLabelText("結束時間"), { target: { value: until } })
    fireEvent.change(screen.getByLabelText("觸發層"), { target: { value: "dlp" } })
    fireEvent.change(screen.getByLabelText("類別"), { target: { value: "TW_ID_NUMBER" } })
    fireEvent.change(screen.getByLabelText("使用者 ID"), { target: { value: userId } })
    fireEvent.click(screen.getByRole("button", { name: "套用篩選" }))

    const filters = {
      since: new Date(since).toISOString(),
      until: new Date(until).toISOString(),
      decision: "block",
      stage: "dlp",
      category: "TW_ID_NUMBER",
      user_id: userId,
    }
    const search = new URLSearchParams(screen.getByLabelText("目前查詢").textContent ?? "")
    expect(Object.fromEntries(search)).toEqual(filters)
    expect(useEvents).toHaveBeenLastCalledWith({ ...filters, page: 1 })
  })

  it("查詢失敗後可重新載入", () => {
    const refetch = vi.fn()
    useEvents.mockReturnValue({ isError: true, refetch })
    renderEvents("")

    expect(screen.getByRole("alert")).toHaveTextContent("無法載入事件")
    fireEvent.click(screen.getByRole("button", { name: "重試" }))
    expect(refetch).toHaveBeenCalledOnce()
  })

  it("更改其他篩選時保留網址中原有的時間精度", () => {
    useEvents.mockReturnValue({ data: page })
    const since = "2026-11-01T09:30:37.500Z"
    renderEvents(`?since=${encodeURIComponent(since)}&page=2`)

    fireEvent.change(screen.getByLabelText("決策"), { target: { value: "flag" } })
    fireEvent.click(screen.getByRole("button", { name: "套用篩選" }))

    expect(useEvents).toHaveBeenLastCalledWith({ since, decision: "flag", page: 1 })
  })
})
