import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, render, screen } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { AppLayout } from "@/layouts/AppLayout"
import { useAuthStore } from "@/stores/auth"
import type { Role } from "@/api/types"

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

function renderFor(role: Role) {
  useAuthStore.setState({
    token: "fake-token",
    user: { id: "user-1", username: role, role, tenant_id: "tenant-1" },
    status: "authenticated",
    error: null,
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(
    <QueryClientProvider client={client}>
      <MemoryRouter>
        <AppLayout />
      </MemoryRouter>
    </QueryClientProvider>,
  )
}

describe("AppLayout role navigation", () => {
  beforeEach(() => window.localStorage.clear())
  afterEach(cleanup)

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
