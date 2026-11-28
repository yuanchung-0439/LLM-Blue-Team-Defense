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
  apiClient: { get: vi.fn(), post: vi.fn(), delete: vi.fn() },
}))
vi.mock("@/layouts/AppLayout", () => ({ AppLayout: () => <Outlet /> }))
vi.mock("@/pages/Dashboard", () => ({ default: () => <h1>監控儀表板</h1> }))
vi.mock("@/pages/Chat", () => ({ default: () => <h1>受保護聊天</h1> }))

const path = "/api/v1/api-keys"
const key = "sk-bt-test-plaintext"
const existing = {
  id: "first", name: "門診服務", owner_username: "staff", user_id: "owner",
  prefix: "sk-bt-first", rate_limit_rpm: 60, daily_token_budget: null,
  revoked_at: null, created_at: "2026-11-15T12:00:00Z",
}
const added = { ...existing, id: "second", name: "掛號服務", prefix: "sk-bt-test", rate_limit_rpm: 90, daily_token_budget: 1200 }
const copy = vi.fn().mockResolvedValue(undefined)

function renderPage(role: Role = "admin") {
  useAuthStore.setState({
    token: "test-token", status: "authenticated",
    user: { id: "staff", username: "staff", role, tenant_id: "tenant" },
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><MemoryRouter initialEntries={["/api-keys"]}><AppRouter /></MemoryRouter></QueryClientProvider>)
  return client
}

beforeEach(() => {
  vi.clearAllMocks()
  vi.mocked(apiClient.get).mockResolvedValue({ data: [existing] })
  vi.mocked(apiClient.post).mockResolvedValue({ data: { ...added, key } })
  vi.mocked(apiClient.delete).mockResolvedValue({ status: 204 })
  vi.stubGlobal("navigator", Object.assign(Object.create(navigator), { clipboard: { writeText: copy } }))
})
afterEach(() => { cleanup(); vi.unstubAllGlobals(); localStorage.clear() })

it("建立後可複製一次性明文，關閉時清除並更新金鑰列表", async () => {
  const client = renderPage()
  const row = await screen.findByRole("row", { name: /門診服務/ })
  expect(row).toHaveTextContent(/sk-bt-first.*staff.*60.*不限.*有效/)
  expect(screen.getByText("Authorization: Bearer <金鑰>")).toBeInTheDocument()

  fireEvent.click(screen.getByRole("button", { name: "新增金鑰" }))
  const form = within(screen.getByRole("dialog", { name: "新增金鑰" }))
  fireEvent.change(form.getByLabelText("用途說明"), { target: { value: "掛號服務" } })
  fireEvent.change(form.getByLabelText("速率限制（次/分）"), { target: { value: "90" } })
  fireEvent.change(form.getByLabelText("每日 token 預算"), { target: { value: "1200" } })
  vi.mocked(apiClient.get).mockResolvedValue({ data: [added, existing] })
  fireEvent.click(form.getByRole("button", { name: "建立金鑰" }))

  expect(await screen.findByText(key)).toBeInTheDocument()
  expect(JSON.stringify(client.getMutationCache().getAll().map((entry) => entry.state))).not.toContain(key)
  expect(screen.getByText("此金鑰只會顯示這一次，關閉後無法再查看")).toBeInTheDocument()
  expect(apiClient.post).toHaveBeenCalledWith(path, { name: "掛號服務", rate_limit_rpm: 90, daily_token_budget: 1200 })
  fireEvent.click(screen.getByRole("button", { name: "複製" }))
  await waitFor(() => expect(copy).toHaveBeenCalledWith(key))
  fireEvent.click(screen.getByRole("button", { name: "關閉" }))
  expect(screen.queryByText(key)).not.toBeInTheDocument()
  expect(await screen.findByRole("row", { name: /掛號服務/ })).toHaveTextContent("1200")
  expect(JSON.stringify(client.getQueriesData({}))).not.toContain(key)
  expect(JSON.stringify(localStorage)).not.toContain(key)
})

it("確認後才撤銷並淡化列表中的金鑰", async () => {
  renderPage()
  fireEvent.click(await screen.findByRole("button", { name: /撤銷.*門診服務/ }))
  const confirm = within(screen.getByRole("dialog", { name: "撤銷金鑰" }))
  expect(apiClient.delete).not.toHaveBeenCalled()
  vi.mocked(apiClient.get).mockResolvedValue({ data: [{ ...existing, revoked_at: existing.created_at }] })
  fireEvent.click(confirm.getByRole("button", { name: "確認撤銷" }))
  expect(await screen.findByRole("row", { name: /已撤銷/ })).toHaveClass("api-keys-revoked")
  expect(apiClient.delete).toHaveBeenCalledWith(path + "/first")
})

it.each([["analyst", "監控儀表板"], ["user", "受保護聊天"]] as const)(
  "%s 直接進入金鑰頁會返回首頁",
  async (role, home) => {
    renderPage(role)
    expect(await screen.findByRole("heading", { name: home })).toBeInTheDocument()
    expect(apiClient.get).not.toHaveBeenCalled()
  },
)
