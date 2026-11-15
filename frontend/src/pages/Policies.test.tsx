import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { cleanup, fireEvent, render, screen, waitFor, within } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { apiClient } from "@/api/client"
import {
  diffConfigs,
  fieldSpec,
  parseJsonWithLine,
  type GuardSchemaItem,
  type JsonSchema,
} from "@/components/policy/schema"
import { Policies } from "@/pages/Policies"
import { useAuthStore } from "@/stores/auth"

vi.mock("@/api/client", async (importOriginal) => ({
  ...(await importOriginal<typeof import("@/api/client")>()),
  apiClient: { get: vi.fn(), post: vi.fn() },
}))

const ACTION_DEF = { Action: { enum: ["allow", "sanitize", "flag", "block"], type: "string" } }
const GUARDS: GuardSchemaItem[] = [
  { name: "input.normalize", stage: "input",
    schema: { $defs: ACTION_DEF, properties: { enabled: { type: "boolean", default: true } } } },
  { name: "prompt.injection", stage: "prompt", schema: { $defs: ACTION_DEF, properties: {
    enabled: { type: "boolean", default: true },
    action: { anyOf: [{ $ref: "#/$defs/Action" }, { type: "null" }], default: null },
    pg_block: { type: "number", minimum: 0, maximum: 1, default: 0.8, title: "Pg Block" },
    zh_flag: { anyOf: [{ type: "number", minimum: 0, maximum: 1 }, { type: "null" }],
               default: null },
  } } },
]
const CONFIG = {
  version: 4, fail_fast: true, on_error: "fail_closed",
  stages: { input: { normalize: { enabled: true } },
            prompt: { injection: { enabled: true, pg_block: 0.97 } } },
}
const VERSIONS = [
  { id: "v4", policy_id: "p1", version: 4, config: CONFIG },
  { id: "v3", policy_id: "p1", version: 3, config: { ...CONFIG, version: 3,
    stages: { ...CONFIG.stages, prompt: { injection: { enabled: true, pg_block: 0.8 } } } } },
]

function renderPage() {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return render(<QueryClientProvider client={client}><Policies /></QueryClientProvider>)
}

describe("schema helpers", () => {
  it("由 JSON Schema 推導滑桿、可為 null 的滑桿與 Action 下拉", () => {
    const root = GUARDS[1].schema
    const props = root.properties as Record<string, JsonSchema>
    expect(fieldSpec("pg_block", props.pg_block, root)).toMatchObject({ kind: "slider", max: 1 })
    expect(fieldSpec("zh_flag", props.zh_flag, root)).toMatchObject({ kind: "slider", nullable: true })
    expect(fieldSpec("action", props.action, root)).toMatchObject({
      kind: "select", nullable: true, options: ["allow", "sanitize", "flag", "block"] })
  })

  it("diff 忽略 version、列出巢狀路徑", () => {
    expect(diffConfigs(VERSIONS[1].config, CONFIG)).toEqual([
      { path: "stages.prompt.injection.pg_block", before: 0.8, after: 0.97 }])
  })

  it("JSON 錯誤附行號", () => {
    expect(parseJsonWithLine('{\n  "a": 1,\n  oops\n}').error).toMatch(/^第 3 行/)
  })
})

describe("Policies", () => {
  beforeEach(() => {
    useAuthStore.setState({
      token: "fake-token", status: "authenticated", error: null,
      user: { id: "admin-1", username: "admin", role: "admin", tenant_id: "tenant-1" },
    })
    vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
      if (url === "/api/v1/policies/active") {
        return { data: { policy_id: "p1", policy_name: "balanced", version_id: "v4", version: 4 } }
      }
      if (url === "/api/v1/policies") return { data: [{ id: "p1", name: "balanced", description: null }] }
      if (url === "/api/v1/guards") return { data: GUARDS }
      return { data: VERSIONS }
    })
    vi.mocked(apiClient.post).mockImplementation(async (url: string, body?: unknown) => {
      if (url.endsWith("/versions")) {
        return { data: { id: "v5", policy_id: "p1", version: 5, config: { ...(body as object), version: 5 } } }
      }
      return { data: {} }
    })
  })
  afterEach(() => { cleanup(); vi.clearAllMocks() })

  it("關閉正規化 → 出現未儲存列 → 確認差異 → 儲存為新版本並啟用（E6 前置）", async () => {
    renderPage()
    const toggle = await screen.findByRole("switch", { name: /正規化.* 啟用/ })
    expect(screen.getByText("v4（生效中）")).toBeInTheDocument()
    expect(screen.queryByRole("region", { name: "尚未儲存的變更" })).toBeNull()

    fireEvent.click(toggle)
    const bar = screen.getByRole("region", { name: "尚未儲存的變更" })
    expect(within(bar).getByText("尚未儲存的變更：1 項")).toBeInTheDocument()

    fireEvent.click(within(bar).getByRole("button", { name: /儲存為 v5 並啟用/ }))
    const dialog = screen.getByRole("dialog")
    expect(within(dialog).getByText("stages.input.normalize.enabled")).toBeInTheDocument()
    fireEvent.click(within(dialog).getByRole("button", { name: "確認" }))

    await waitFor(() => expect(screen.getByRole("status")).toHaveTextContent("v5 已生效"))
    const posted = vi.mocked(apiClient.post).mock.calls
    expect(posted[0][0]).toBe("/api/v1/policies/p1/versions")
    expect(posted[0][1]).toMatchObject({ stages: { input: { normalize: { enabled: false } } } })
    expect(posted[0][1]).not.toHaveProperty("version")
    expect(posted[1]).toEqual(["/api/v1/policies/p1/activate", { version_id: "v5" }])
  })

  it("未列出的 Guard 顯示為停用；滑桿調整門檻", async () => {
    renderPage()
    fireEvent.click(await screen.findByRole("button", { name: "設定" }))
    const slider = screen.getByLabelText(/Prompt Guard 2 直接阻擋門檻/)
    fireEvent.change(slider, { target: { value: "0.9" } })
    expect(screen.getByText("尚未儲存的變更：1 項")).toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: /捨棄/ }))
    expect(screen.queryByText(/尚未儲存的變更/)).toBeNull()
  })

  it("比較版本列出差異", async () => {
    renderPage()
    await screen.findByText("v4（生效中）")
    fireEvent.change(screen.getByLabelText(/比較版本/), { target: { value: "v3" } })
    expect(screen.getByText("stages.prompt.injection.pg_block")).toBeInTheDocument()
  })

  it("驗證人工審查門檻，並將有效的設定儲存為策略版本", async () => {
    renderPage()
    const panel = await screen.findByRole("region", { name: "人工審查" })
    const score = within(panel).getByLabelText("高風險分數門檻")
    fireEvent.change(score, { target: { value: "1.2" } })
    expect(within(panel).getByRole("alert")).toHaveTextContent("0 到 1")
    expect(screen.getByRole("button", { name: /儲存為 v5/ })).toBeDisabled()

    fireEvent.change(score, { target: { value: "0.7" } })
    fireEvent.change(within(panel).getByLabelText("中風險處置"), { target: { value: "hold" } })
    fireEvent.click(within(panel).getByRole("checkbox", { name: /input.normalize/ }))
    expect(within(panel).queryByRole("alert")).not.toBeInTheDocument()
    fireEvent.click(screen.getByRole("button", { name: /儲存為 v5/ }))
    fireEvent.click(within(screen.getByRole("dialog")).getByRole("button", { name: "確認" }))
    await waitFor(() => expect(apiClient.post).toHaveBeenCalledWith("/api/v1/policies/p1/versions",
      expect.objectContaining({
        review: expect.objectContaining({
          high_score: 0.7, medium_mode: "hold", high_guards: expect.arrayContaining(["input.normalize"]),
        }),
      }),
    ))
  })

  it("非管理員只能檢視", async () => {
    useAuthStore.setState({ user: { id: "a", username: "analyst", role: "analyst", tenant_id: "t" } })
    renderPage()
    expect(await screen.findByRole("switch", { name: /正規化.* 啟用/ })).toBeDisabled()
  })
})
