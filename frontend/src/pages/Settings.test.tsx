import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { MemoryRouter, useLocation } from "react-router-dom"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { apiClient } from "@/api/client"
import type { Role, SystemInfo } from "@/api/types"
import AppRouter from "@/router"
import { useAuthStore } from "@/stores/auth"

vi.mock("@/api/client", async (importOriginal) => ({
  ...await importOriginal<typeof import("@/api/client")>(),
  apiClient: { get: vi.fn(), post: vi.fn(), delete: vi.fn() },
}))

const systemInfo: SystemInfo = {
  version: "0.1.0",
  default_model: "ollama/breeze2:8b",
  judge_model: "ollama/qwen3:4b-instruct",
  moderation_model: "ollama/moderation",
  guard_models_enabled: true,
  ollama_reachable: true,
  ollama_models: ["breeze2:8b", "qwen3:4b-instruct"],
}

async function getDefaultResponse(url: string) {
  if (url === "/api/v1/system/info") return { data: systemInfo }
  if (url === "/api/v1/policies/active") return { data: { policy_name: "balanced", version: 1 } }
  throw new Error("非預期的查詢")
}

function CurrentPath() {
  return <output aria-label="目前路徑">{useLocation().pathname}</output>
}

function renderRoute(role: Role, path = "/settings") {
  useAuthStore.setState({
    token: "fake-token",
    user: { id: "user-1", username: role, role, tenant_id: "tenant-1" },
    status: "authenticated",
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <AppRouter />
        <CurrentPath />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  vi.resetAllMocks()
  vi.mocked(apiClient.get).mockImplementation(getDefaultResponse)
})

afterEach(() => {
  cleanup()
  useAuthStore.setState(useAuthStore.getInitialState())
})

describe("監控路由", () => {
  it.each(["/dashboard", "/events", "/events/req_1"])("一般使用者開啟 %s 時返回聊天", (path) => {
    renderRoute("user", path)

    expect(screen.getByLabelText("目前路徑")).toHaveTextContent("/chat")
    expect(screen.getByRole("heading", { name: "受保護聊天" })).toBeInTheDocument()
  })
})

describe("系統設定", () => {
  it.each([["analyst", "/dashboard"], ["user", "/chat"]] as const)(
    "%s 直接開啟設定頁會返回角色首頁",
    (role, path) => {
      renderRoute(role)

      expect(screen.getByLabelText("目前路徑")).toHaveTextContent(path)
      expect(screen.queryByRole("heading", { name: "系統設定" })).not.toBeInTheDocument()
    },
  )

  it("管理員確認後才會重置 Demo 資料", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({
      data: { status: "reset", active_policy: "balanced", active_policy_version: 7 },
    })
    renderRoute("admin")

    // jsdom 尚未實作原生對話框的開關方法。
    const dialogElement = screen.getByRole("dialog", { hidden: true }) as HTMLDialogElement
    dialogElement.showModal = () => { dialogElement.open = true }
    dialogElement.close = () => { dialogElement.open = false }

    const reset = screen.getByRole("button", { name: "重置 Demo 資料" })
    fireEvent.click(reset)
    const dialog = screen.getByRole("dialog", { name: "確認重置 Demo 資料" })
    expect(apiClient.post).not.toHaveBeenCalled()
    fireEvent.click(within(dialog).getByRole("button", { name: "取消" }))
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument()
    expect(apiClient.post).not.toHaveBeenCalled()

    fireEvent.click(reset)
    fireEvent.click(screen.getByRole("button", { name: "確認重置" }))
    expect(await screen.findByText("Demo 資料已重置")).toBeInTheDocument()
    expect(apiClient.post).toHaveBeenCalledTimes(1)
    expect(apiClient.post).toHaveBeenCalledWith("/api/v1/demo/reset")
  })

  it("Ollama 無法連線時顯示紅色狀態", async () => {
    vi.mocked(apiClient.get).mockImplementation(async (url) =>
      url === "/api/v1/system/info"
        ? { data: { ...systemInfo, ollama_reachable: false, ollama_models: [] } }
        : getDefaultResponse(url),
    )
    renderRoute("admin")

    const status = await screen.findByLabelText("Ollama 連線狀態")
    expect(status).toHaveTextContent("無法連線")
    expect(status).toHaveClass("settings-status--error")
  })

  it("顯示模型、Guard 狀態與 Ollama 已下載模型", async () => {
    renderRoute("admin")

    const info = await screen.findByRole("region", { name: "系統資訊" })
    expect(await within(info).findByText(systemInfo.default_model)).toBeInTheDocument()
    expect(within(info).getByText(systemInfo.judge_model)).toBeInTheDocument()
    expect(within(info).getByText(systemInfo.moderation_model)).toBeInTheDocument()
    expect(within(info).getByText("已啟用")).toBeInTheDocument()
    expect(within(info).getByLabelText("Ollama 連線狀態")).toHaveTextContent("可連線")
    expect(within(info).getByText("qwen3:4b-instruct")).toBeInTheDocument()
  })

  it("顯示預熱進度和完成結果", async () => {
    let finishWarmup: (result: { data: Record<string, unknown> }) => void = () => undefined
    vi.mocked(apiClient.post).mockReturnValue(new Promise((resolve) => { finishWarmup = resolve }))
    renderRoute("admin")

    fireEvent.click(screen.getByRole("button", { name: "預熱模型" }))
    expect(await screen.findByRole("progressbar", { name: "模型預熱進度" })).toBeInTheDocument()
    expect(screen.getByRole("button", { name: "預熱模型" })).toBeDisabled()

    finishWarmup({ data: { status: "ready", decision: "allow", guards: 4, llm_called: true, latency_ms: 120 } })
    expect(await screen.findByText("模型預熱完成")).toBeInTheDocument()
    expect(screen.getByText("120 毫秒")).toBeInTheDocument()
    expect(screen.queryByRole("progressbar")).not.toBeInTheDocument()
    expect(apiClient.post).toHaveBeenCalledWith("/api/v1/demo/warmup")
  })

  it("根據 API 結果更新背景流量狀態並顯示錯誤", async () => {
    vi.mocked(apiClient.post).mockResolvedValue({ data: { status: "already_running" } })
    vi.mocked(apiClient.delete)
      .mockRejectedValueOnce(new Error("連線中斷"))
      .mockResolvedValueOnce({ data: { status: "stopped" } })
    renderRoute("admin")

    const status = screen.getByLabelText("背景流量狀態")
    expect(status).toHaveTextContent("未確認")
    fireEvent.click(screen.getByRole("button", { name: "啟動背景流量" }))
    expect(await screen.findByText("背景流量已在執行")).toBeInTheDocument()
    expect(status).toHaveTextContent("執行中")

    fireEvent.click(screen.getByRole("button", { name: "停止背景流量" }))
    expect(await screen.findByRole("alert")).toHaveTextContent("連線中斷")
    expect(status).toHaveTextContent("最後確認：執行中")

    fireEvent.click(screen.getByRole("button", { name: "停止背景流量" }))
    expect(await screen.findByText("背景流量已停止")).toBeInTheDocument()
    expect(status).toHaveTextContent("已停止")
    expect(apiClient.delete).toHaveBeenCalledWith("/api/v1/demo/traffic")
  })

  it("依步驟 ID 讀取並顯示快照", async () => {
    vi.mocked(apiClient.get).mockImplementation(async (url) => {
      if (url === "/api/v1/demo/snapshots/step%20one") {
        return { data: { step_id: "step one", response: "預存回應", metadata: { policy: "balanced" } } }
      }
      if (url.startsWith("/api/v1/demo/snapshots/")) throw new Error("找不到 Demo 快照")
      return getDefaultResponse(url)
    })
    renderRoute("admin")

    const step = screen.getByRole("textbox", { name: "步驟 ID" })
    const view = screen.getByRole("button", { name: "檢視快照" })
    expect(view).toBeDisabled()
    fireEvent.change(step, { target: { value: " step one " } })
    fireEvent.click(view)
    expect(await screen.findByText("快照已載入")).toBeInTheDocument()
    expect(screen.getByText("預存回應")).toBeInTheDocument()
    expect(screen.getByText(/"policy": "balanced"/)).toBeInTheDocument()

    fireEvent.change(step, { target: { value: "missing" } })
    fireEvent.click(view)
    expect(await screen.findByRole("alert")).toHaveTextContent("找不到 Demo 快照")
    expect(screen.queryByText("預存回應")).not.toBeInTheDocument()
  })
})
