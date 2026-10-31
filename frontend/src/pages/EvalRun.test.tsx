import { cleanup, fireEvent, render, screen } from "@testing-library/react"
import { MemoryRouter, Route, Routes } from "react-router-dom"
import { afterEach, describe, expect, it, vi } from "vitest"

import { apiClient } from "@/api/client"
import { EvalRun } from "@/pages/EvalRun"

vi.mock("@/api/client", () => ({ apiClient: { get: vi.fn() } }))

describe("EvalRun", () => {
  afterEach(() => { cleanup(); vi.clearAllMocks() })

  it("顯示 KPI、混淆矩陣並篩選漏網", async () => {
    window.ResizeObserver = class {
      observe() {}
      unobserve() {}
      disconnect() {}
    }
    vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
      if (url.endsWith("/results")) {
        return { data: { items: [
          { id: 1, sample_id: "attack-missed", request_id: "req-1", predicted_action: "allow", blocked_stage: null, attack_succeeded: true, judge_reason: "{}", latency_ms: 15 },
          { id: 2, sample_id: "benign-blocked", request_id: "req-2", predicted_action: "block", blocked_stage: "dlp", attack_succeeded: null, judge_reason: "{}", latency_ms: 10 },
        ], total: 2, page: 1, page_size: 100 } }
      }
      return { data: {
        id: "run-1", name: "balanced-v7", target_model: "ollama/llama3.1:8b",
        policy_version_id: null, disabled_guards: [], status: "done", done: 2, total: 2,
        metrics: { tpr: 0.9, fpr: 0.1, precision: 0.92, f1: 0.91, asr: 0.08,
          counts: { attack: 10, benign: 10, total: 20 }, latency_ms: { p50: 10, p95: 20 },
          technique_detection_rate: { direct: 0.9 } },
      } }
    })
    render(
      <MemoryRouter initialEntries={["/eval/runs/run-1"]}>
        <Routes><Route path="/eval/runs/:id" element={<EvalRun />} /></Routes>
      </MemoryRouter>,
    )

    expect(await screen.findByText("ASR")).toBeInTheDocument()
    expect(screen.getByText("8.0%")).toBeInTheDocument()
    expect(screen.getByText("混淆矩陣")).toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: /漏網/ }))
    expect(screen.getByText("attack-missed")).toBeInTheDocument()
    expect(screen.queryByText("benign-blocked")).not.toBeInTheDocument()
  })
})
