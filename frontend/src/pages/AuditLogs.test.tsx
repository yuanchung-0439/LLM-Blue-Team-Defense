import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { MemoryRouter, Outlet } from "react-router-dom"
import { afterEach, beforeEach, expect, it, vi } from "vitest"

import { apiClient } from "@/api/client"
import type { Role } from "@/api/types"
import AppRouter from "@/router"
import { useAuthStore } from "@/stores/auth"

vi.mock("@/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/client")>()),
  apiClient: { get: vi.fn() },
}))
vi.mock("@/layouts/AppLayout", () => ({ AppLayout: () => <Outlet /> }))
vi.mock("@/pages/Dashboard", () => ({ default: () => <h1>監控儀表板</h1> }))

const path = "/api/v1/audit-logs"
const updated = {
  id: 3, actor_id: "staff", actor_username: "門診管理員", action: "policy.update",
  target_type: "policy", target_id: "policy-3", created_at: "2026-11-15T12:00:00Z",
  before: { config: { limits: { old: 1, same: true } }, tags: [{ a: 1, b: 2 }] },
  after: { config: { limits: { old: 2, same: true } }, tags: [{ b: 2, a: 1 }] },
}
const created = { ...updated, id: 2, action: "system.sample", actor_id: null, actor_username: null, before: null }
const deleted = { ...updated, id: 1, action: "dictionary.delete", target_id: "dict-1", after: null }

function renderPage(role: Role = "admin") {
  useAuthStore.setState({
    token: "test-token", status: "authenticated",
    user: { id: "staff", username: "staff", role, tenant_id: "tenant" },
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><MemoryRouter initialEntries={["/audit-logs"]}><AppRouter /></MemoryRouter></QueryClientProvider>)
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(apiClient.get).mockImplementation(async (url, config) => {
    if (url === path + "/facets") {
      return { data: { actions: ["policy.update", "system.sample"], target_types: ["policy"] } }
    }
    const { action, cursor } = (config?.params ?? {}) as { action?: string; cursor?: string }
    if (cursor) return { data: { items: [created, deleted], next_cursor: null } }
    if (action) return { data: { items: [created], next_cursor: null } }
    return { data: { items: [updated], next_cursor: "3" } }
  })
})
afterEach(() => { cleanup(); vi.useRealTimers() })

it("列出操作者與中文動作，展開巢狀變動並追加下一頁", async () => {
  renderPage()
  const row = await screen.findByRole("row", { name: /門診管理員.*更新策略.*policy-3/ })
  fireEvent.click(row)
  expect(screen.getByText("config.limits.old")).toBeInTheDocument()
  expect(screen.queryByText(/config\.limits\.same|^tags$/)).not.toBeInTheDocument()
  expect(screen.getByText("1")).toHaveClass("audit-logs-before")
  expect(screen.getByText("2")).toHaveClass("audit-logs-after")

  fireEvent.click(screen.getByRole("button", { name: "載入更多" }))
  const system = await screen.findByRole("row", { name: /系統.*system.sample/ })
  expect(apiClient.get).toHaveBeenCalledWith(path, expect.objectContaining({ params: expect.objectContaining({ cursor: "3" }) }))
  fireEvent.click(within(system).getByRole("button"))
  expect(screen.getByText("新增")).toBeInTheDocument()
  fireEvent.click(screen.getByRole("row", { name: /刪除詞庫.*dict-1/ }))
  expect(screen.getByText("刪除", { exact: true })).toBeInTheDocument()
  expect(screen.queryByRole("button", { name: "載入更多" })).not.toBeInTheDocument()
})

it("使用篩選選項送出動作、對象類型及時間下界", async () => {
  vi.useFakeTimers({ toFake: ["Date"] })
  vi.setSystemTime(new Date(2026, 10, 15, 12))
  renderPage()
  const action = screen.getByLabelText("動作")
  await within(action).findByRole("option", { name: "更新策略" })
  fireEvent.change(action, { target: { value: "system.sample" } })
  fireEvent.change(screen.getByLabelText("對象類型"), { target: { value: "policy" } })
  fireEvent.change(screen.getByLabelText("時間範圍"), { target: { value: "today" } })
  await waitFor(() => expect(apiClient.get).toHaveBeenLastCalledWith(path, expect.objectContaining({
    params: expect.objectContaining({
      action: "system.sample", target_type: "policy", since: new Date(2026, 10, 15).toISOString(), cursor: undefined,
    }),
  })))
  expect(await screen.findByRole("row", { name: /系統.*system.sample/ })).toBeInTheDocument()
  expect(screen.queryByText("門診管理員")).not.toBeInTheDocument()
})

it("分析師直接進入稽核頁會返回首頁", async () => {
  renderPage("analyst")
  expect(await screen.findByRole("heading", { name: "監控儀表板" })).toBeInTheDocument()
  expect(apiClient.get).not.toHaveBeenCalled()
})
