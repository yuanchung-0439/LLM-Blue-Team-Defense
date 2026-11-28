import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { act, cleanup, fireEvent, render, screen, within } from "@testing-library/react"
import { MemoryRouter, Route, Routes } from "react-router-dom"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { AppLayout } from "@/layouts/AppLayout"
import { LiveEventFeed } from "@/components/dashboard/LiveEventFeed"
import { useSSE } from "@/hooks/useSSE"
import { useAuthStore } from "@/stores/auth"
import type { Role } from "@/api/types"

vi.mock("@/hooks/useSSE", () => ({ useSSE: vi.fn() }))

vi.mock("@/api/client", async (importOriginal) => {
  const client = await importOriginal<typeof import("@/api/client")>()
  return {
    ...client,
    apiClient: client.createApiClient({
      getToken: () => null,
      adapter: async (config) => ({
        config,
        data: config.url === "/api/v1/system/info"
          ? {
              version: "0.1.0",
              default_model: "ollama/breeze2:8b",
              judge_model: "ollama/judge",
              moderation_model: "ollama/moderation",
              guard_models_enabled: true,
              ollama_reachable: true,
              ollama_models: ["breeze2:8b"],
            }
          : { policy_name: "balanced", version: 1 },
        headers: {},
        status: 200,
        statusText: "OK",
      }),
    }),
  }
})

function renderFor(role: Role, path = "/chat") {
  useAuthStore.setState({
    token: "fake-token",
    user: { id: "user-1", username: role, role, tenant_id: "tenant-1" },
    status: "authenticated",
    error: null,
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(
    <QueryClientProvider client={client}>
      <MemoryRouter initialEntries={[path]}>
        <Routes>
          <Route element={<AppLayout />}>
            <Route path="dashboard" element={<LiveEventFeed />} />
            <Route path="events" element={<h1>事件清單</h1>} />
            <Route path="events/:requestId" element={<h1>事件詳情</h1>} />
            <Route path="chat" element={<h1>聊天</h1>} />
          </Route>
        </Routes>
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

beforeEach(() => {
  window.localStorage.clear()
  vi.mocked(useSSE).mockReset()
  vi.mocked(useSSE).mockReturnValue({ status: "open", error: null, close: vi.fn() })
})

afterEach(() => {
  cleanup()
  vi.useRealTimers()
})

describe("AppLayout role navigation", () => {
  it("頂欄顯示閘道品牌副標", () => {
    renderFor("admin")

    expect(screen.getByText("藍隊防禦閘道")).toBeInTheDocument()
  })

  it("一般使用者只看到聊天與演練台", () => {
    renderFor("user")

    expect(screen.getByRole("link", { name: /受保護聊天/ })).toBeInTheDocument()
    expect(screen.getByRole("link", { name: /攻防演練台/ })).toBeInTheDocument()
    expect(screen.queryByRole("link", { name: /監控儀表板/ })).not.toBeInTheDocument()
    expect(screen.queryByRole("link", { name: /策略管理/ })).not.toBeInTheDocument()
  })

  it("分析師看到監控與唯讀防禦設定", () => {
    renderFor("analyst")

    expect(screen.getByRole("link", { name: /監控儀表板/ })).toBeInTheDocument()
    expect(screen.getByRole("link", { name: /策略管理.*唯讀/ })).toBeInTheDocument()
    expect(screen.queryByRole("link", { name: /系統設定/ })).not.toBeInTheDocument()
  })

  it("管理員看到完整導覽", () => {
    renderFor("admin")

    expect(screen.getByRole("link", { name: /詞庫管理/ })).toBeInTheDocument()
    expect(screen.getByRole("link", { name: /評測中心/ })).toBeInTheDocument()
    expect(screen.getByRole("link", { name: /系統設定/ })).toBeInTheDocument()
  })

  it("頂端列顯示系統預設模型並移除 ollama 前綴", async () => {
    renderFor("admin")

    expect(await screen.findByText("模型：breeze2:8b")).toBeInTheDocument()
  })
})

function publish(id: number, decision: "block" | "flag" = "block", severity = "high", source = {
  guard: "input.injection_rules", category: "rule:ignore_previous", stage: "input",
}) {
  const [, options] = vi.mocked(useSSE).mock.lastCall ?? []
  options?.onMessage?.({
    id: "", event: "security_event",
    data: JSON.stringify({ request_id: `req-${id}`, decision, severity, ...source }),
  })
}

describe("全域告警", () => {
  it("只顯示最新三則攔截或高嚴重度事件，支援手動關閉並在八秒後消失", () => {
    vi.useFakeTimers()
    renderFor("admin")

    act(() => publish(0, "flag", "medium"))
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    expect(screen.queryByText("高嚴重度：提示注入")).not.toBeInTheDocument()

    act(() => {
      publish(1, "block", "low")
      publish(2, "block", "low")
      publish(3, "flag", "critical")
      publish(4)
    })

    const toasts = within(screen.getByLabelText("即時通知"))
    expect(toasts.getAllByRole("link").map((link) => link.getAttribute("href")))
      .toEqual(["/events/req-2", "/events/req-3", "/events/req-4"])
    expect(toasts.getAllByText(/注入規則快篩 · /)).toHaveLength(3)
    fireEvent.click(toasts.getByRole("button", { name: "關閉 高嚴重度：提示注入" }))
    act(() => vi.advanceTimersByTime(7999))
    expect(toasts.getAllByRole("link")).toHaveLength(2)
    act(() => vi.advanceTimersByTime(1))
    expect(toasts.queryAllByRole("link")).toHaveLength(0)
  })

  it("分析師點擊告警會開啟事件詳情", () => {
    renderFor("analyst")
    act(() => publish(1))

    fireEvent.click(screen.getByRole("link", { name: /已攔截：提示注入/ }))

    expect(screen.getByRole("heading", { name: "事件詳情" })).toBeInTheDocument()
    expect(screen.queryByText("已攔截：提示注入")).not.toBeInTheDocument()
  })

  it("記住靜音偏好，點開未讀告警後清零", () => {
    const view = renderFor("admin")
    fireEvent.click(screen.getByRole("button", { name: "告警靜音" }))
    view.unmount()
    renderFor("admin")
    expect(screen.getByRole("button", { name: "告警靜音" })).toHaveAttribute("aria-pressed", "true")

    act(() => {
      publish(1)
      publish(2)
    })
    expect(screen.queryByRole("alert")).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole("link", { name: "未讀告警 2 則" }))
    expect(screen.getByRole("heading", { name: "事件清單" })).toBeInTheDocument()
    expect(screen.queryByRole("link", { name: /未讀告警/ })).not.toBeInTheDocument()
  })

  it("一般使用者不訂閱或顯示告警", () => {
    renderFor("user")

    expect(vi.mocked(useSSE).mock.calls.some(([url, options]) =>
      url === "/api/v1/stream/events" && options?.enabled !== false,
    )).toBe(false)
    expect(screen.queryByRole("button", { name: "告警靜音" })).not.toBeInTheDocument()
    expect(screen.queryByLabelText("即時通知")).not.toBeInTheDocument()
  })

  it("儀表板事件清單和告警共用訂閱，且只顯示一則通知", () => {
    renderFor("admin", "/dashboard")
    expect(vi.mocked(useSSE).mock.calls.filter(([url]) => url === "/api/v1/stream/events"))
      .toHaveLength(1)

    act(() => publish(1))

    expect(within(screen.getByRole("region", { name: "即時事件" })).getByRole("link"))
      .toHaveAttribute("href", "/events/req-1")
    expect(screen.getAllByLabelText("即時通知")).toHaveLength(1)
    expect(screen.getAllByRole("alert")).toHaveLength(1)
  })

  it("同一請求的攔截與風險升級分別顯示", () => {
    renderFor("admin")
    act(() => {
      publish(1)
      publish(1, "flag", "high", { guard: "runtime.risk", category: "risk_elevated", stage: "runtime" })
    })

    const toasts = within(screen.getByLabelText("即時通知"))
    expect(toasts.getByRole("link", { name: /已攔截：提示注入/ })).toBeInTheDocument()
    expect(toasts.getByRole("link", { name: /已自動升級防禦/ })).toBeInTheDocument()
  })
})
