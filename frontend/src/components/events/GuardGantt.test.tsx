import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it } from "vitest"

import type { GuardResultResponse } from "@/api/types"
import { GuardGantt } from "@/components/events/GuardGantt"

const base: Omit<GuardResultResponse, "seq" | "stage" | "guard" | "latency_ms"> = {
  direction: "input", action: "allow", score: null, reasons: [], findings: [], error: null,
}

describe("GuardGantt", () => {
  afterEach(cleanup)

  it("依序排層，以同層最長耗時推算下一層起點，並按決策著色", () => {
    render(<GuardGantt results={[
      { ...base, seq: 3, stage: "output", guard: "output.pii_mask", latency_ms: 40 },
      { ...base, seq: 1, stage: "dlp", guard: "dlp.pii", latency_ms: 50, action: "sanitize" },
      { ...base, seq: 0, stage: "input", guard: "input.normalize", latency_ms: 10 },
      { ...base, seq: 2, stage: "dlp", guard: "dlp.keyword", latency_ms: 20 },
    ]} />)

    const pii = screen.getByLabelText("dlp.pii：10 ms 起，耗時 50 ms")
    expect(pii).toHaveStyle({ left: "10%", width: "50%" })
    expect(pii).toHaveClass("guard-gantt__bar--sanitize")
    expect(screen.getByLabelText("dlp.keyword：10 ms 起，耗時 20 ms"))
      .toHaveStyle({ left: "10%", width: "20%" })
    expect(screen.getByLabelText("output.pii_mask：60 ms 起，耗時 40 ms"))
      .toHaveStyle({ left: "60%", width: "40%" })
    expect(screen.getByText("100 ms")).toBeInTheDocument()
  })

  it("沒有 Guard 結果時顯示空狀態", () => {
    render(<GuardGantt results={[]} />)
    expect(screen.getByText("沒有 Guard 執行紀錄")).toBeInTheDocument()
  })
})
