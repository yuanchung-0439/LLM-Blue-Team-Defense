import { StrictMode } from "react"
import { cleanup, render, waitFor } from "@testing-library/react"
import { afterEach, describe, expect, it, vi } from "vitest"
import type { FetchEventSourceInit } from "@microsoft/fetch-event-source"

import { useSSE } from "@/hooks/useSSE"

const fetchEventSource = vi.hoisted(() =>
  vi.fn<(url: string, init: FetchEventSourceInit) => Promise<void>>(
    () => new Promise<void>(() => undefined),
  ),
)

vi.mock("@microsoft/fetch-event-source", () => ({ fetchEventSource }))

function Probe() {
  const { status } = useSSE("/api/v1/stream/events", { method: "POST", body: { live: true } })
  return <span>{status}</span>
}

describe("useSSE", () => {
  afterEach(() => {
    cleanup()
    fetchEventSource.mockClear()
    window.localStorage.clear()
  })

  it("在 StrictMode 重複掛載時中止舊連線，只保留新連線", async () => {
    render(
      <StrictMode>
        <Probe />
      </StrictMode>,
    )

    await waitFor(() => expect(fetchEventSource).toHaveBeenCalledTimes(2))
    const firstSignal = fetchEventSource.mock.calls[0][1].signal
    const secondSignal = fetchEventSource.mock.calls[1][1].signal
    expect(firstSignal?.aborted).toBe(true)
    expect(secondSignal?.aborted).toBe(false)
  })

  it("斷線重連採指數退避並設上限", async () => {
    render(<Probe />)
    await waitFor(() => expect(fetchEventSource).toHaveBeenCalledTimes(1))
    const options = fetchEventSource.mock.calls[0][1]

    expect(options.onerror?.(new Error("offline"))).toBe(1000)
    expect(options.onerror?.(new Error("offline"))).toBe(2000)
    expect(options.onerror?.(new Error("offline"))).toBe(4000)
    expect(options.onerror?.(new Error("offline"))).toBe(8000)
    expect(options.onerror?.(new Error("offline"))).toBe(15000)
    expect(options.onerror?.(new Error("offline"))).toBe(15000)
  })
})
