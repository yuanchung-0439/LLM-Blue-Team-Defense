import { QueryClient, QueryClientProvider } from "@tanstack/react-query"
import { act, cleanup, renderHook, waitFor } from "@testing-library/react"
import type { AxiosAdapter } from "axios"
import type { PropsWithChildren } from "react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { apiClient } from "@/api/client"
import {
  useDashboardByCategory,
  useDashboardByGuard,
  useDashboardSummary,
  useDashboardTimeseries,
  useDashboardTopUsers,
  useDemoActions,
  useRequestDetail,
  useSecurityEvents,
  useSystemInfo,
} from "@/api/hooks"

const { adapter } = vi.hoisted(() => ({ adapter: vi.fn<AxiosAdapter>() }))

vi.mock("@/api/client", async (importOriginal) => {
  const client = await importOriginal<typeof import("@/api/client")>()
  return { ...client, apiClient: client.createApiClient({ adapter, getToken: () => null }) }
})

const summary = {
  total_requests: 8,
  blocked_requests: 1,
  block_rate: 0.125,
  average_latency_ms: 85,
  total_cost_usd: 0,
}

function renderApiHook<T>(hook: () => T) {
  const client = new QueryClient({ defaultOptions: { queries: { retry: false } } })
  return renderHook(hook, {
    wrapper: ({ children }: PropsWithChildren) => (
      <QueryClientProvider client={client}>{children}</QueryClientProvider>
    ),
  })
}

function requestedUri(index = 0) {
  return apiClient.getUri({ ...adapter.mock.calls[index][0], baseURL: "" })
}

beforeEach(() => {
  adapter.mockReset()
  adapter.mockImplementation(async (config) => ({
    config,
    data: config.url === "/api/v1/dashboard/summary" ? summary : {},
    headers: {},
    status: 200,
    statusText: "OK",
  }))
})
afterEach(cleanup)

describe("API 查詢", () => {
  it.each([
    ["系統資訊", () => useSystemInfo(), "/api/v1/system/info"],
    ["儀表板摘要", () => useDashboardSummary("7d"), "/api/v1/dashboard/summary?range=7d"],
    [
      "時間序列",
      () => useDashboardTimeseries("blocked", "1h", "24h"),
      "/api/v1/dashboard/timeseries?metric=blocked&interval=1h&range=24h",
    ],
    ["Guard 指標", () => useDashboardByGuard("7d"), "/api/v1/dashboard/by-guard?range=7d"],
    ["類別指標", () => useDashboardByCategory("30d"), "/api/v1/dashboard/by-category?range=30d"],
    [
      "高風險使用者",
      () => useDashboardTopUsers("90d", 5),
      "/api/v1/dashboard/top-users?range=90d&limit=5",
    ],
    ["請求詳情", () => useRequestDetail("req-1"), "/api/v1/events/requests/req-1"],
    [
      "安全事件",
      () => useSecurityEvents({ status: "open", severity: "high", page: 2, page_size: 10 }),
      "/api/v1/events/security?status=open&severity=high&page=2&page_size=10",
    ],
  ] as const)("%s 以 GET 傳送正確的路徑和參數", async (_name, hook, uri) => {
    const { result } = renderApiHook<{ isSuccess: boolean }>(hook)

    await waitFor(() => expect(result.current.isSuccess).toBe(true))
    expect(adapter).toHaveBeenCalledTimes(1)
    expect(adapter.mock.calls[0][0].method).toBe("get")
    expect(requestedUri()).toBe(uri)
  })

  it("儀表板摘要直接回傳後端欄位", async () => {
    const { result } = renderApiHook(useDashboardSummary)

    await waitFor(() => expect(result.current.data).toEqual(summary))
  })

  it("缺少請求 ID 時不查詢詳情", () => {
    const { result } = renderApiHook(() => useRequestDetail(undefined))

    expect(result.current.fetchStatus).toBe("idle")
    expect(adapter).not.toHaveBeenCalled()
  })
})

describe("Demo 操作", () => {
  it("重置、預熱、啟動及停止流量各自呼叫對應端點", async () => {
    const { result } = renderApiHook(useDemoActions)

    await act(async () => {
      await result.current.reset.mutateAsync()
      await result.current.warmup.mutateAsync()
      await result.current.startTraffic.mutateAsync()
      await result.current.stopTraffic.mutateAsync()
    })

    expect(adapter.mock.calls.map(([config], index) => [config.method, requestedUri(index)])).toEqual([
      ["post", "/api/v1/demo/reset"],
      ["post", "/api/v1/demo/warmup"],
      ["post", "/api/v1/demo/traffic"],
      ["delete", "/api/v1/demo/traffic"],
    ])
  })
})
