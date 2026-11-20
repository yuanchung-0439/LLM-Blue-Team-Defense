import { cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { afterEach, describe, expect, it, vi } from "vitest"

import { apiClient } from "@/api/client"
import { Eval } from "@/pages/Eval"

vi.mock("@/api/client", () => ({ apiClient: { get: vi.fn(), post: vi.fn() } }))

const dataset = {
  id: "dataset-1",
  name: "規則回歸集",
  kind: "mixed",
  source: "ci_small.jsonl",
  language: "zh-TW",
  description: null,
  sample_count: 50,
}
const run = {
  id: "run-1",
  name: "balanced-v7",
  policy_version_id: "policy-7",
  disabled_guards: [],
  target_model: "ollama/llama3.1:8b",
  status: "running",
  metrics: null,
  done: 25,
  total: 50,
}

describe("Eval", () => {
  afterEach(() => { cleanup(); vi.clearAllMocks() })

  it("顯示評測進度與資料集筆數", async () => {
    vi.mocked(apiClient.get).mockImplementation(async (url: string) => ({
      data: url.endsWith("/datasets") ? [dataset] : [run],
    }))
    render(<MemoryRouter><Eval /></MemoryRouter>)

    expect(await screen.findByText("balanced-v7")).toBeInTheDocument()
    expect(screen.getByText("25 / 50")).toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "新增評測" }))
    expect(screen.getByText("規則回歸集 · 50 筆")).toBeInTheDocument()
  })

  it("建立評測時送出選定資料集與停用 Guard", async () => {
    vi.mocked(apiClient.get).mockImplementation(async (url: string) => ({
      data: url.endsWith("/datasets") ? [dataset] : [],
    }))
    vi.mocked(apiClient.post).mockResolvedValue({ data: { ...run, status: "queued", done: 0 } })
    render(<MemoryRouter><Eval /></MemoryRouter>)
    fireEvent.click(await screen.findByRole("button", { name: "新增評測" }))
    fireEvent.click(screen.getByRole("checkbox", { name: /規則回歸集/ }))
    expect(screen.getByText(/建立時固定為當時啟用的策略版本/)).toBeInTheDocument()
    expect(screen.getByText(/只涵蓋輸入層與輸出層/)).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText("停用 Guard"), {
      target: { value: "prompt.injection, prompt.judge" },
    })
    fireEvent.click(screen.getByRole("button", { name: "開始評測" }))

    await waitFor(() => expect(apiClient.post).toHaveBeenCalledWith("/api/v1/eval/runs", {
      name: "",
      dataset_ids: ["dataset-1"],
      policy_version_id: null,
      target_model: "ollama/breeze2:8b",
      disabled_guards: ["prompt.injection", "prompt.judge"],
    }))
  })

  it("評測連結會開啟表單並預選資料集", async () => {
    vi.mocked(apiClient.get).mockImplementation(async (url: string) => ({
      data: url.endsWith("/datasets") ? [dataset] : [],
    }))
    render(<MemoryRouter initialEntries={["/eval?dataset=dataset-1"]}><Eval /></MemoryRouter>)

    expect(await screen.findByRole("checkbox", { name: /規則回歸集/ })).toBeChecked()
  })

  it("評測列表端點不可用時仍可選擇資料集", async () => {
    vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
      if (url.endsWith("/datasets")) return { data: [dataset] }
      throw new Error("runs list 尚未實作")
    })
    render(<MemoryRouter><Eval /></MemoryRouter>)

    fireEvent.click(await screen.findByRole("button", { name: "新增評測" }))
    expect(await screen.findByRole("checkbox", { name: /規則回歸集/ })).toBeInTheDocument()
  })
})
