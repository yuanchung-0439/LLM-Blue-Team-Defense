import { act, cleanup, render, screen } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { LiveEventFeed } from "@/components/dashboard/LiveEventFeed"
import { LiveEventContext, useSecurityAlerts } from "@/components/events/liveEvents"
import { useSSE } from "@/hooks/useSSE"

vi.mock("@/hooks/useSSE", () => ({ useSSE: vi.fn() }))

afterEach(cleanup)

function Feed() {
  const { events, status } = useSecurityAlerts(true)
  return <MemoryRouter><LiveEventContext.Provider value={{ events, status }}><LiveEventFeed /></LiveEventContext.Provider></MemoryRouter>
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
    render(<Feed />)
    expect(useSSE).toHaveBeenCalledWith("/api/v1/stream/events", expect.anything())

    act(() => {
      for (let id = 1; id <= 51; id += 1) publish(id)
    })

    const events = screen.getAllByRole("link")
    expect(events).toHaveLength(50)
    expect(events[0]).toHaveAttribute("href", "/events/req-51")
    expect(events[49]).toHaveAttribute("href", "/events/req-2")
  })

  it("重連時顯示提示並保留已收到的事件", () => {
    const { rerender } = render(<Feed />)
    act(() => publish(1))
    vi.mocked(useSSE).mockReturnValue({ status: "reconnecting", error: new Error(), close: vi.fn() })

    rerender(<Feed />)

    expect(screen.getByRole("status")).toHaveTextContent("連線中斷，重試中")
    expect(screen.getByRole("link")).toHaveAttribute("href", "/events/req-1")
  })
})
