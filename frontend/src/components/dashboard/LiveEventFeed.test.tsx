import { act, cleanup, render, screen, within } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { LiveEventFeed } from "@/components/dashboard/LiveEventFeed"
import { useSSE } from "@/hooks/useSSE"

vi.mock("@/hooks/useSSE", () => ({ useSSE: vi.fn() }))

afterEach(cleanup)

function renderFeed() {
  render(<MemoryRouter><LiveEventFeed /></MemoryRouter>)
}

function publish(id: number, severity = "medium") {
  const [, options] = vi.mocked(useSSE).mock.lastCall!
  options?.onMessage?.({
    id: "",
    event: "security_event",
    data: JSON.stringify({
      request_id: `req-${id}`,
      decision: severity === "high" ? "block" : "flag",
      stage: "input",
      guard: "injection_rules",
      category: `類別 ${id}`,
      severity,
    }),
  })
}

describe("即時事件流", () => {
  beforeEach(() => {
    vi.mocked(useSSE).mockReset()
    vi.mocked(useSSE).mockReturnValue({ status: "open", error: null, close: vi.fn() })
  })

  it("只保留最新 50 筆，最新一筆置頂並連到事件詳情", () => {
    renderFeed()
    expect(useSSE).toHaveBeenCalledWith("/api/v1/stream/events", expect.anything())

    act(() => {
      for (let id = 1; id <= 51; id += 1) publish(id)
    })

    const events = screen.getAllByRole("link")
    expect(events).toHaveLength(50)
    expect(events[0]).toHaveAttribute("href", "/events/req-51")
    expect(events[49]).toHaveAttribute("href", "/events/req-2")
  })

  it("只將高嚴重度事件交給即時通知", () => {
    renderFeed()
    act(() => {
      publish(1)
      publish(2, "high")
    })

    const notifications = within(screen.getByLabelText("即時通知"))
    expect(notifications.getByRole("alert")).toHaveTextContent("類別 2")
    expect(notifications.queryByText(/類別 1/)).not.toBeInTheDocument()
  })

  it("重連時顯示提示並保留已收到的事件", () => {
    const { rerender } = render(<MemoryRouter><LiveEventFeed /></MemoryRouter>)
    act(() => publish(1))
    vi.mocked(useSSE).mockReturnValue({ status: "reconnecting", error: new Error(), close: vi.fn() })

    rerender(<MemoryRouter><LiveEventFeed /></MemoryRouter>)

    expect(screen.getByRole("status")).toHaveTextContent("連線中斷，重試中")
    expect(screen.getByRole("link")).toHaveAttribute("href", "/events/req-1")
  })
})
