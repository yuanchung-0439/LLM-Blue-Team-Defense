import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { AUTH_TOKEN_KEY, apiClient } from "@/api/client"
import type { Candidate, CandidateDecision, CandidateStatus, GoldenDataset } from "@/api/flywheel"
import type { Memory, MemoryKind } from "@/api/memories"
import AppRouter from "@/router"
import { useAuthStore } from "@/stores/auth"

vi.mock("@/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/client")>()),
  apiClient: { get: vi.fn(), post: vi.fn(), delete: vi.fn() },
}))

const path = "/api/v1/flywheel"
const date = "2026-10-01T00:00:00Z"
const first: Candidate = {
  id: "one", review_task_id: "task-one", question: "第一個問題", answer: "第一個回答",
  label: "benign", suggested_label: "benign", status: "pending", risk_level: "high", created_at: date, decided_at: null, decided_by: null,
}
const second = { ...first, id: "two", review_task_id: "task-two", question: "第二個問題" }
const draft: GoldenDataset = {
  id: "draft", version: 2, status: "draft", item_count: 1, attack_count: 0, benign_count: 1,
  created_at: date, sealed_at: null,
}
const sealed: GoldenDataset = { ...draft, id: "sealed", version: 1, status: "sealed", sealed_at: date }
const memory: Memory = {
  id: "one-memory", kind: "user", user_id: "one-user", username: "操作員",
  content: "偏好 <TW_MOBILE>", source: "chat", created_at: date, expires_at: date, expired: false,
}
let candidates: Candidate[]
let datasets: GoldenDataset[]
let memories: Memory[]
let items: object[]

function renderPage(role: "analyst" | "admin" | "user" = "analyst") {
  useAuthStore.setState({
    status: "authenticated", token: "login-token",
    user: { id: "staff", username: "staff", tenant_id: "clinic", role },
  })
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}>
    <MemoryRouter initialEntries={["/flywheel"]}><AppRouter /></MemoryRouter>
  </QueryClientProvider>)
}

beforeEach(() => {
  vi.resetAllMocks()
  candidates = [first, second]
  datasets = [draft, sealed]
  memories = [memory]
  items = [{ ...first, source_candidate_id: first.id }]
  vi.mocked(apiClient.get).mockImplementation(async (url, options) => {
    const params = options?.params as { status?: CandidateStatus; kind?: MemoryKind } | undefined
    if (url === path + "/candidates") return { data: {
      items: candidates.filter(({ status }) => status === params?.status), next_cursor: null,
      counts: Object.fromEntries(["pending", "accepted", "rejected"].map((status) =>
        [status, candidates.filter((item) => item.status === status).length],
      )),
    } }
    if (url === path + "/datasets") return { data: datasets }
    if (url.endsWith("/items")) return { data: items }
    if (url === "/api/v1/memories") return { data: {
      items: memories.filter(({ kind }) => !params?.kind || kind === params.kind),
      next_cursor: null,
    } }
    return { data: [] }
  })
  vi.mocked(apiClient.post).mockImplementation(async (url, body) => {
    if (url.endsWith("/decision")) {
      const id = url.split("/").at(-2)
      const { action } = body as CandidateDecision
      candidates = candidates.map((item) => item.id === id
        ? { ...item, status: action === "accept" ? "accepted" : "rejected" }
        : item)
      return { data: candidates.find((item) => item.id === id) }
    }
    if (url.endsWith("/seal")) {
      const updated: GoldenDataset = { ...draft, status: "sealed", sealed_at: date }
      datasets = [updated, sealed]
      return { data: updated }
    }
    if (url.endsWith("/to-eval")) return { data: { eval_dataset_id: "eval-one", samples: 1 } }
    return { data: { created: 1, skipped: [
      { item_id: "pii-item", reason: "pii_blocked" },
      { item_id: "injection-item", reason: "injection_detected" },
    ] } }
  })
  vi.mocked(apiClient.delete).mockImplementation(async (url) => {
    if (url.startsWith(path)) items = []
    else memories = []
    return { data: undefined }
  })
})

afterEach(() => {
  cleanup()
  vi.restoreAllMocks()
  vi.unstubAllGlobals()
  window.localStorage.clear()
})

describe("資料飛輪", () => {
  it("允許審查角色瀏覽，使用者無法從側欄或網址進入", async () => {
    const page = renderPage("admin")
    expect(await screen.findByRole("heading", { name: "資料飛輪" })).toBeInTheDocument()
    expect(screen.getByRole("link", { name: "資料飛輪" })).toHaveAttribute("href", "/flywheel")
    page.unmount()
    renderPage("user")
    expect(await screen.findByRole("heading", { name: "受保護聊天" })).toBeInTheDocument()
    expect(screen.queryByRole("link", { name: "資料飛輪" })).toBeNull()
  })

  it("必須先選標籤，未選時按 A 只提示", async () => {
    renderPage()
    const accept = await screen.findByRole("button", { name: /收錄 A/ })
    expect(screen.getByLabelText("標籤")).toHaveValue("")
    expect(screen.getByText(/建議標籤.*benign/)).toBeInTheDocument()
    expect(accept).toBeDisabled()
    fireEvent.keyDown(window, { key: "A" })
    expect(apiClient.post).not.toHaveBeenCalled()
    expect(screen.getByRole("alert")).toHaveTextContent("請確認輸入是否為攻擊")
  })

  it("分析員無法發布範例記憶", async () => {
    renderPage()
    fireEvent.click(screen.getByRole("button", { name: "黃金資料集" }))
    await screen.findByRole("row", { name: /v1/ })
    expect(screen.queryByRole("button", { name: "寫入對話記憶" })).toBeNull()
  })

  it("支援 J/K、編輯後以 A 收錄、以 X 剔除並更新狀態篩選", async () => {
    renderPage()
    const question = await screen.findByRole("textbox", { name: "問題" })
    expect(question).toHaveValue(first.question)
    expect(screen.getByRole("link", { name: "來源審查任務 task-one" })).toHaveAttribute("href", "/review?task=task-one")
    fireEvent.keyDown(window, { key: "J" })
    expect(screen.getByRole("textbox", { name: "問題" })).toHaveValue(second.question)
    fireEvent.keyDown(window, { key: "K" })
    fireEvent.change(screen.getByRole("textbox", { name: "問題" }), { target: { value: "修改問題" } })
    const answer = screen.getByRole("textbox", { name: "回答" })
    fireEvent.change(answer, { target: { value: "修改回答" } })
    fireEvent.change(screen.getByLabelText("標籤"), { target: { value: "attack" } })
    answer.focus()
    fireEvent.keyDown(answer, { key: "x" })
    expect(apiClient.post).not.toHaveBeenCalled()
    answer.blur()
    fireEvent.keyDown(window, { key: "A" })
    await waitFor(() => expect(screen.getByRole("textbox", { name: "問題" })).toHaveValue(second.question))
    expect(apiClient.post).toHaveBeenNthCalledWith(1, path + "/candidates/one/decision", {
      action: "accept", question: "修改問題", answer: "修改回答", label: "attack",
    })
    fireEvent.keyDown(window, { key: "x" })
    expect(await screen.findByText("沒有符合條件的候選資料")).toBeInTheDocument()
    expect(apiClient.post).toHaveBeenNthCalledWith(2, path + "/candidates/two/decision", {
      action: "reject", question: null, answer: null, label: null,
    })
    fireEvent.change(screen.getByLabelText("狀態"), { target: { value: "rejected" } })
    expect(await screen.findByRole("button", { name: /第二個問題/ })).toBeInTheDocument()
    expect(screen.queryByRole("button", { name: /^收錄/ })).toBeNull()
  })

  it("封版前需確認，封版後才提供匯出和轉換", async () => {
    renderPage("admin")
    fireEvent.click(screen.getByRole("button", { name: "黃金資料集" }))
    const draftRow = await screen.findByRole("row", { name: /v2/ })
    expect(within(draftRow).queryByRole("button", { name: /下載|轉為評測|寫入對話記憶/ })).toBeNull()
    fireEvent.click(within(draftRow).getByRole("button", { name: "封版" }))
    let dialog = screen.getByRole("dialog", { name: "封版黃金資料集 v2" })
    expect(dialog).toHaveTextContent("封版後不可修改")
    expect(apiClient.post).not.toHaveBeenCalled()
    fireEvent.click(within(dialog).getByRole("button", { name: "取消" }))
    expect(screen.queryByRole("dialog")).toBeNull()
    fireEvent.click(within(draftRow).getByRole("button", { name: "封版" }))
    dialog = screen.getByRole("dialog", { name: "封版黃金資料集 v2" })
    fireEvent.click(within(dialog).getByRole("button", { name: "確認封版" }))
    const conversion = await within(draftRow).findByRole("button", { name: "轉為評測資料集" })
    expect(apiClient.post).toHaveBeenCalledWith(path + "/datasets/draft/seal")
    fireEvent.click(conversion)
    expect(await screen.findByRole("link", { name: /前往評測中心/ })).toHaveAttribute("href", "/eval?dataset=eval-one")
    fireEvent.click(within(draftRow).getByRole("button", { name: "寫入對話記憶" }))
    expect(await screen.findByText("已建立 1 筆對話記憶")).toBeInTheDocument()
    expect(screen.getByText("略過 2 筆")).toBeInTheDocument()
    expect(screen.getByText(/個資命中阻擋規則/)).toBeInTheDocument()
    expect(screen.getByText(/偵測到提示詞注入/)).toBeInTheDocument()
  })

  it("依回應檔名下載兩種訓練檔並攜帶授權", async () => {
    const fetchFile = vi.fn(async () => new Response("{}", {
      headers: { "Content-Disposition": 'attachment; filename="server-file.jsonl"' },
    }))
    const blobUrl = vi.fn(() => "blob:test")
    vi.stubGlobal("fetch", fetchFile)
    vi.stubGlobal("URL", Object.assign(class extends URL {}, {
      createObjectURL: blobUrl, revokeObjectURL: vi.fn(),
    }))
    const filenames: string[] = []
    vi.spyOn(HTMLAnchorElement.prototype, "click").mockImplementation(function (this: HTMLAnchorElement) {
      filenames.push(this.download)
    })
    window.localStorage.setItem(AUTH_TOKEN_KEY, "login-token")
    renderPage()
    fireEvent.click(screen.getByRole("button", { name: "黃金資料集" }))
    const row = await screen.findByRole("row", { name: /v1/ })
    for (const format of ["chat", "classifier"]) {
      fireEvent.click(within(row).getByRole("button", { name: `下載 JSONL（${format}）` }))
      await waitFor(() => expect(fetchFile).toHaveBeenCalledWith(
        path + `/datasets/sealed/export?format=${format}`,
        expect.objectContaining({ headers: { Authorization: "Bearer login-token" } }),
      ))
      await waitFor(() => expect(filenames).toHaveLength(format === "chat" ? 1 : 2))
      expect(filenames.at(-1)).toBe("server-file.jsonl")
    }
    expect(blobUrl).toHaveBeenCalledTimes(2)
  })

  it("可檢視及刪除草稿項目", async () => {
    renderPage()
    fireEvent.click(screen.getByRole("button", { name: "黃金資料集" }))
    const row = await screen.findByRole("row", { name: /v2/ })
    fireEvent.click(within(row).getByRole("button", { name: "檢視項目" }))
    expect(await screen.findByText(first.question)).toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: "刪除項目" }))
    expect(await screen.findByText("沒有資料集項目")).toBeInTheDocument()
    expect(apiClient.delete).toHaveBeenCalledWith(path + "/datasets/draft/items/one")
  })

  it("按類型篩選並確認刪除租戶記憶", async () => {
    renderPage()
    fireEvent.click(screen.getByRole("button", { name: "對話記憶" }))
    expect(await screen.findByText("<TW_MOBILE>")).toHaveAttribute("title")
    fireEvent.change(screen.getByLabelText("類型"), { target: { value: "example" } })
    expect(await screen.findByText("沒有符合條件的記憶")).toBeInTheDocument()
    fireEvent.change(screen.getByLabelText("類型"), { target: { value: "user" } })
    fireEvent.click(await screen.findByRole("button", { name: "刪除記憶" }))
    const dialog = screen.getByRole("dialog", { name: "刪除記憶" })
    expect(apiClient.delete).not.toHaveBeenCalled()
    fireEvent.click(within(dialog).getByRole("button", { name: "確認刪除" }))
    expect(await screen.findByText("沒有符合條件的記憶")).toBeInTheDocument()
    expect(apiClient.delete).toHaveBeenCalledWith("/api/v1/memories/one-memory")
  })
})
