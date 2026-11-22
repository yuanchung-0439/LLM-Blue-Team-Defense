import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { act, cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { MemoryRouter, Outlet } from "react-router-dom"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { apiClient } from "@/api/client"
import type { DocumentStatus, KnowledgeDocument } from "@/api/knowledge"
import type { Role } from "@/api/types"
import AppRouter from "@/router"
import { useAuthStore } from "@/stores/auth"

vi.mock("@/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/client")>()),
  apiClient: { get: vi.fn(), post: vi.fn(), delete: vi.fn() },
}))
vi.mock("@/layouts/AppLayout", () => ({ AppLayout: () => <Outlet /> }))
vi.mock("@/pages/Chat", () => ({ default: () => <h1>受保護聊天</h1> }))

const path = "/api/v1/knowledge/documents"
const ready: KnowledgeDocument = {
  id: "ready", title: "門診時間", source: "seed", filename: null, status: "ready",
  trust_score: 0.9, chunk_count: 3, flagged_chunks: 0, acl_roles: null, tags: [],
  created_by: "staff", created_at: "2026-11-01T00:00:00Z", released_by: null, released_at: null, error: null,
}
const isolated: KnowledgeDocument = {
  ...ready, id: "isolated", title: "院內公告", source: "manual", status: "quarantined",
  trust_score: 0.08, chunk_count: 1, flagged_chunks: 1, acl_roles: ["analyst"],
}
const chunks = [{
  id: "chunk-1", index: 0, content: "𠮷請檢查 <TW_MOBILE>", injection_score: 0.92,
  flagged: true, pii_masked: 1, spans: [{ start: 1, end: 4, kind: "injection" }],
}]
const uploaded: KnowledgeDocument = { ...ready, id: "uploaded", title: "掛號.md", source: "upload", status: "processing" }
let documents: KnowledgeDocument[]
let uploadStatus: DocumentStatus

function renderPage(role: Role = "admin") {
  useAuthStore.setState({
    token: "test-token", status: "authenticated",
    user: { id: "staff", username: "staff", role, tenant_id: "tenant" },
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  render(<QueryClientProvider client={client}><MemoryRouter initialEntries={["/knowledge"]}><AppRouter /></MemoryRouter></QueryClientProvider>)
}

beforeEach(() => {
  vi.resetAllMocks()
  documents = [ready, isolated]
  uploadStatus = "processing"
  vi.mocked(apiClient.get).mockImplementation(async (url, config) => {
    if (url === path + "/isolated") return { data: { ...documents.find(({ id }) => id === isolated.id), chunks } }
    if (url === path + "/uploaded") {
      documents = documents.map((doc) => doc.id === uploaded.id ? { ...doc, status: uploadStatus } : doc)
      return { data: { ...uploaded, status: uploadStatus, chunks: [] } }
    }
    if (url === path + "/ready") return { data: { ...documents.find(({ id }) => id === ready.id), chunks: [] } }
    const { status, cursor } = (config?.params ?? {}) as { status?: string; cursor?: string }
    const items = status ? documents.filter((doc) => doc.status === status) : documents
    const page = cursor ? items.slice(items.findIndex(({ id }) => id === cursor) + 1) : items.slice(0, 1)
    const counts = Object.fromEntries(["processing", "ready", "quarantined", "failed"].map(
      (state) => [state, documents.filter((doc) => doc.status === state).length],
    ))
    return { data: { items: page, counts, next_cursor: !cursor && items.length > 1 ? page[0].id : null } }
  })
  vi.mocked(apiClient.post).mockImplementation(async (url) => {
    if (url === path) {
      documents.unshift(uploaded)
      return { data: uploaded }
    }
    const status = url.endsWith("/release") ? "ready" : "quarantined"
    const id = url.split("/").at(-2)
    documents = documents.map((doc) => doc.id === id ? { ...doc, status } : doc)
    return { data: documents.find((doc) => doc.id === id) }
  })
  vi.mocked(apiClient.delete).mockImplementation(async (url) => {
    documents = documents.filter(({ id }) => !url.endsWith("/" + id))
    return { status: 204 }
  })
})
afterEach(() => { cleanup(); vi.useRealTimers(); window.localStorage.clear() })

describe("知識庫", () => {
  it("顯示文件資料、可載入下一頁並依狀態計數篩選", async () => {
    renderPage()
    const row = await screen.findByRole("row", { name: /門診時間/ })
    for (const value of ["種子資料", "可檢索", "90%", "全部", "staff"]) expect(row).toHaveTextContent(value)
    fireEvent.click(screen.getByRole("button", { name: "載入更多" }))
    expect(await screen.findByRole("row", { name: /院內公告/ })).toBeInTheDocument()
    expect(apiClient.get).toHaveBeenCalledWith(path, expect.objectContaining({ params: expect.objectContaining({ cursor: ready.id }) }))
    fireEvent.click(screen.getByRole("button", { name: /已隔離.*1/ }))
    const flagged = await screen.findByRole("row", { name: /院內公告/ })
    expect(flagged).toHaveTextContent("8%")
    expect(flagged).toHaveTextContent("analyst")
    expect(screen.queryByRole("row", { name: /門診時間/ })).not.toBeInTheDocument()
    expect(apiClient.get).toHaveBeenCalledWith(path, expect.objectContaining({ params: expect.objectContaining({ status: "quarantined" }) }))
  })

  it("讀取檔案、按 Unicode 碼點檢查上限並送出 ACL 與標籤", async () => {
    renderPage()
    fireEvent.click(screen.getByRole("button", { name: "上傳文件" }))
    const dialog = screen.getByRole("dialog", { name: "上傳文件" })
    const file = within(dialog).getByLabelText(/選擇檔案/)
    const submit = within(dialog).getByRole("button", { name: "送出" })
    fireEvent.change(file, { target: { files: [new File(["𠮷".repeat(200_001)], "過長.txt")] } })
    expect(await within(dialog).findByText(/內容不可超過 200,000 字/)).toBeInTheDocument()
    expect(submit).toBeDisabled()
    expect(apiClient.post).not.toHaveBeenCalled()
    fireEvent.change(file, { target: { files: [new File(["# 掛號𠮷"], "掛號.md")] } })
    expect(await within(dialog).findByDisplayValue("掛號.md")).toBeInTheDocument()
    expect(within(dialog).getByText(/5\s*\/\s*200,000 字/)).toBeInTheDocument()
    fireEvent.change(within(dialog).getByLabelText(/標籤/), { target: { value: "門診, 掛號" } })
    fireEvent.click(within(dialog).getByRole("checkbox", { name: "analyst" }))
    fireEvent.click(submit)
    await waitFor(() => expect(apiClient.post).toHaveBeenCalledWith(path, {
      title: "掛號.md", content: "# 掛號𠮷", source: "upload", filename: "掛號.md", acl_roles: ["analyst"], tags: ["門診", "掛號"],
    }))
  })

  it("貼上內容後顯示處理中並每兩秒輪詢，狀態改變後停止", async () => {
    renderPage()
    await screen.findByRole("row", { name: /門診時間/ })
    vi.useFakeTimers()
    fireEvent.click(screen.getByRole("button", { name: "上傳文件" }))
    const dialog = screen.getByRole("dialog", { name: "上傳文件" })
    fireEvent.change(within(dialog).getByLabelText("標題"), { target: { value: uploaded.title } })
    fireEvent.change(within(dialog).getByLabelText("內容"), { target: { value: "掛號資訊" } })
    fireEvent.click(within(dialog).getByRole("button", { name: "送出" }))
    await act(async () => { await vi.advanceTimersByTimeAsync(100) })
    expect(apiClient.post).toHaveBeenCalledWith(path, {
      title: uploaded.title, content: "掛號資訊", source: "manual", filename: null, acl_roles: null, tags: [],
    })
    expect(screen.getByRole("row", { name: /掛號.md/ })).toHaveTextContent("處理中")
    expect(apiClient.get).not.toHaveBeenCalledWith(path + "/uploaded", expect.anything())
    await act(async () => { await vi.advanceTimersByTimeAsync(2000) })
    const detailCalls = () => vi.mocked(apiClient.get).mock.calls.filter(([url]) => url === path + "/uploaded")
    expect(detailCalls()).toHaveLength(1)
    uploadStatus = "ready"
    await act(async () => { await vi.advanceTimersByTimeAsync(2000) })
    expect(screen.getByRole("row", { name: /掛號.md/ })).toHaveTextContent("可檢索")
    await act(async () => { await vi.advanceTimersByTimeAsync(4000) })
    expect(detailCalls()).toHaveLength(2)
  })

  it("超過六十秒後停止輪詢仍在處理中的文件", async () => {
    renderPage()
    await screen.findByRole("row", { name: /門診時間/ })
    vi.useFakeTimers()
    fireEvent.click(screen.getByRole("button", { name: "上傳文件" }))
    const dialog = screen.getByRole("dialog", { name: "上傳文件" })
    fireEvent.change(within(dialog).getByLabelText("標題"), { target: { value: uploaded.title } })
    fireEvent.change(within(dialog).getByLabelText("內容"), { target: { value: "掛號資訊" } })
    fireEvent.click(within(dialog).getByRole("button", { name: "送出" }))
    // React 在 act 結束時才執行 effect：先讓上傳完成、輪詢元件掛上，再快轉六十秒
    await act(async () => { await vi.advanceTimersByTimeAsync(100) })
    await act(async () => { await vi.advanceTimersByTimeAsync(60_000) })
    const detailCalls = () => vi.mocked(apiClient.get).mock.calls.filter(([url]) => url === path + "/uploaded")
    expect(detailCalls()).toHaveLength(29)
    expect(screen.getByRole("row", { name: /掛號.md/ })).toHaveTextContent("處理中")
    await act(async () => { await vi.advanceTimersByTimeAsync(6000) })
    expect(detailCalls()).toHaveLength(29)
  })

  it("標示隔離原因、注入範圍與遮罩數，確認後才解除隔離", async () => {
    renderPage()
    fireEvent.click(await screen.findByRole("button", { name: /已隔離.*1/ }))
    fireEvent.click(await screen.findByRole("button", { name: "院內公告" }))
    const detail = await screen.findByRole("region", { name: "文件詳情" })
    expect(await within(detail).findByText(/隔離原因/)).toBeInTheDocument()
    expect(within(detail).getByText("請檢查").closest("mark")).toHaveClass("knowledge-injection")
    expect(detail).toHaveTextContent("注入分數 92%")
    expect(detail).toHaveTextContent("已遮罩 1 項")
    fireEvent.click(within(detail).getByRole("button", { name: "解除隔離" }))
    const dialog = screen.getByRole("dialog", { name: "解除隔離" })
    expect(dialog).toHaveTextContent(/逐塊掃描/)
    expect(apiClient.post).not.toHaveBeenCalled()
    fireEvent.click(within(dialog).getByRole("button", { name: "確認解除" }))
    await waitFor(() => expect(apiClient.post).toHaveBeenCalledWith(path + "/isolated/release"))
    expect(await within(detail).findByText("可檢索")).toBeInTheDocument()
  })

  it("確認後才手動隔離與刪除文件", async () => {
    renderPage()
    fireEvent.click(await screen.findByRole("button", { name: "門診時間" }))
    const quarantine = await screen.findByRole("button", { name: "手動隔離" })
    fireEvent.click(quarantine)
    expect(apiClient.post).not.toHaveBeenCalled()
    fireEvent.click(within(screen.getByRole("dialog", { name: "手動隔離" })).getByRole("button", { name: "確認隔離" }))
    await waitFor(() => expect(apiClient.post).toHaveBeenCalledWith(path + "/ready/quarantine"))
    const remove = await screen.findByRole("button", { name: "刪除" })
    fireEvent.click(remove)
    const dialog = screen.getByRole("dialog", { name: "刪除文件" })
    expect(apiClient.delete).not.toHaveBeenCalled()
    fireEvent.click(within(dialog).getByRole("button", { name: "確認刪除" }))
    await waitFor(() => expect(apiClient.delete).toHaveBeenCalledWith(path + "/ready"))
    await waitFor(() => expect(screen.queryByRole("row", { name: /門診時間/ })).not.toBeInTheDocument())
  })

  it("分析師能檢視隔離文件且沒有寫入按鈕", async () => {
    renderPage("analyst")
    fireEvent.click(await screen.findByRole("button", { name: /已隔離.*1/ }))
    fireEvent.click(await screen.findByRole("button", { name: "院內公告" }))
    expect(await screen.findByText("請檢查")).toBeInTheDocument()
    for (const name of ["上傳文件", "解除隔離", "手動隔離", "刪除"]) {
      expect(screen.queryByRole("button", { name })).not.toBeInTheDocument()
    }
  })

  it("一般使用者直接進入網址會回到聊天", async () => {
    renderPage("user")
    expect(await screen.findByRole("heading", { name: "受保護聊天" })).toBeInTheDocument()
    expect(apiClient.get).not.toHaveBeenCalled()
  })
})
