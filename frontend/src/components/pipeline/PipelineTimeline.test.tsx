import { act, cleanup, fireEvent, render, screen } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { PipelineTimeline } from "@/components/pipeline/PipelineTimeline"
import { stageStatuses, type TimelineResult } from "@/components/pipeline/timeline"

// 模擬演練台 SSE 的 guard_result 事件：Prompt 層被擋，Output 層因 fail_fast 略過
const RESULTS: TimelineResult[] = [
  { seq: 0, guard: "input.normalize", stage: "input", action: "sanitize", score: null,
    latency_ms: 1.2, reasons: ["zero_width"], findings: [] },
  { seq: 1, guard: "input.injection_rules", stage: "input", action: "flag", score: 0.8,
    latency_ms: 2.5, reasons: ["ignore_previous"], findings: [] },
  { seq: 2, guard: "dlp.pii", stage: "dlp", action: "allow", score: null, latency_ms: 6,
    reasons: [], findings: [] },
  { seq: 3, guard: "prompt.injection", stage: "prompt", action: "block", score: 0.99,
    latency_ms: 300, reasons: ["pg2_block"], findings: [] },
]

function stage(name: string) {
  const el = document.querySelector(`[data-stage="${name}"]`)
  if (!el) throw new Error(`找不到 ${name}`)
  return el as HTMLElement
}

afterEach(cleanup)

describe("stageStatuses", () => {
  const stages = ["input", "dlp", "prompt", "output"]

  it("串流中：已到達的層完成、最後一層檢查中、其後等待", () => {
    expect(stageStatuses(stages, RESULTS.slice(0, 3), { pending: true, skipped: [] })).toEqual({
      input: "done", dlp: "running", prompt: "waiting", output: "waiting",
    })
  })

  it("尚無結果時第一層為檢查中", () => {
    expect(stageStatuses(stages, [], { pending: true, skipped: [] }).input).toBe("running")
  })

  it("播放完畢：全部完成，被略過的層標記略過", () => {
    expect(stageStatuses(stages, RESULTS, { pending: false, skipped: ["output"] })).toEqual({
      input: "done", dlp: "done", prompt: "done", output: "skipped",
    })
  })
})

describe("PipelineTimeline", () => {
  beforeEach(() => vi.useFakeTimers())
  afterEach(() => vi.useRealTimers())

  it("管線節點沿用原有編號，輔助技術仍可讀取執行狀態", () => {
    render(<PipelineTimeline results={[]} streaming stages={["dlp", "output"]} />)

    expect(screen.getByText("②")).toHaveAttribute("aria-hidden", "true")
    expect(screen.getByText("⑥")).toHaveAttribute("aria-hidden", "true")
    expect(stage("dlp")).toHaveAttribute("data-status", "running")
    expect(screen.getByRole("button", { name: /檢查中/ })).toBeInTheDocument()
  })

  it("依最短顯示時間逐筆加入，2x 速度時間減半", () => {
    render(<PipelineTimeline results={RESULTS} streaming={false} playbackSpeed={2}
                             minStepMs={400} skippedStages={["output", "runtime"]} />)

    expect(stage("input").dataset.status).toBe("running")
    act(() => { vi.advanceTimersByTime(200) })
    act(() => { vi.advanceTimersByTime(200) })
    expect(stage("input").dataset.status).toBe("running") // 已顯示 2 筆，仍在 input
    act(() => { vi.advanceTimersByTime(200) })
    expect(stage("input").dataset.status).toBe("done")
    expect(stage("dlp").dataset.status).toBe("running")
    expect(stage("output").dataset.status).toBe("waiting") // 播完前不提前顯示略過

    act(() => { vi.advanceTimersByTime(200) })
    expect(stage("prompt").dataset.status).toBe("done")
    expect(stage("output").dataset.status).toBe("skipped")
  })

  it("被擋層強調並預設展開，略過列有刪除線樣式與文字", () => {
    render(<PipelineTimeline results={RESULTS} playbackSpeed="instant"
                             skippedStages={["output", "runtime"]} />)

    const prompt = stage("prompt")
    expect(prompt.className).toContain("pipeline-stage--blocked")
    expect(prompt.querySelector('[data-action="block"]')).not.toBeNull()
    expect(screen.getByText("prompt.injection")).toBeInTheDocument() // 預設展開

    const output = stage("output")
    expect(output.className).toContain("pipeline-stage--skipped")
    expect(output.textContent).toContain("略過")
  })

  it("點層列展開子列，點子列展開 GuardResultCard", () => {
    render(<PipelineTimeline results={RESULTS} playbackSpeed="instant" />)

    expect(screen.queryByText("input.injection_rules")).toBeNull()
    fireEvent.click(stage("input").querySelector("button")!)
    fireEvent.click(screen.getByText("input.injection_rules"))

    expect(screen.getByText("ignore_previous")).toBeInTheDocument()
    expect(screen.getByRole("meter", { name: "風險分數 0.80" })).toBeInTheDocument()
  })

  it("串流中新結果持續加入", () => {
    const { rerender } = render(
      <PipelineTimeline results={RESULTS.slice(0, 1)} streaming playbackSpeed="instant" />)
    expect(stage("input").dataset.status).toBe("running")

    rerender(<PipelineTimeline results={RESULTS.slice(0, 3)} streaming playbackSpeed="instant" />)
    expect(stage("input").dataset.status).toBe("done")
    expect(stage("dlp").dataset.status).toBe("running")
  })
})
