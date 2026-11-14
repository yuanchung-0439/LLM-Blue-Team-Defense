import type { AxiosAdapter } from "axios"
import { afterEach, beforeEach, describe, expect, it } from "vitest"

import { AUTH_TOKEN_KEY, createApiClient } from "@/api/client"
import { queryClient } from "@/api/query-client"
import { createAuthStore } from "@/stores/auth"
import { useChatStore } from "@/stores/chat"

describe("auth store", () => {
  beforeEach(() => window.localStorage.clear())
  afterEach(() => queryClient.clear())

  it("以 JSON body 登入、保存 token 並取得目前使用者", async () => {
    const bodies: unknown[] = []
    const adapter: AxiosAdapter = async (config) => {
      if (config.url === "/api/v1/auth/login") {
        bodies.push(JSON.parse(String(config.data)))
        return {
          config,
          data: { access_token: "fake-jwt", token_type: "bearer" },
          headers: {},
          status: 200,
          statusText: "OK",
        }
      }
      return {
        config,
        data: { id: "u1", username: "admin", role: "admin", tenant_id: "t1" },
        headers: {},
        status: 200,
        statusText: "OK",
      }
    }
    const store = createAuthStore(createApiClient({ adapter, getToken: () => "fake-jwt" }))

    await store.getState().login("admin", "fake-password")

    expect(bodies).toEqual([{ username: "admin", password: "fake-password" }])
    expect(store.getState().user?.role).toBe("admin")
    expect(window.localStorage.getItem(AUTH_TOKEN_KEY)).toBe("fake-jwt")
  })

  it("登出和成功登入都取消未完成查詢並清除查詢快取", async () => {
    const adapter: AxiosAdapter = async (config) => ({
      config,
      data: config.url === "/api/v1/auth/login"
        ? { access_token: "fake-jwt", token_type: "bearer" }
        : { id: "u1", username: "admin", role: "admin", tenant_id: "t1" },
      headers: {},
      status: 200,
      statusText: "OK",
    })
    const store = createAuthStore(createApiClient({ adapter }))

    for (const transition of [
      () => store.getState().login("admin", "fake-password"),
      () => store.getState().logout(),
    ]) {
      queryClient.setQueryData(["events", "previous"], { private: true })
      const controller = new AbortController()
      const pending = queryClient.fetchQuery({
        queryKey: ["dashboard", "pending"],
        queryFn: ({ signal }) => new Promise(() => {
          signal.addEventListener("abort", () => controller.abort(), { once: true })
        }),
      }).catch((error: unknown) => error)

      await transition()

      expect(controller.signal.aborted).toBe(true)
      expect(queryClient.getQueryCache().getAll()).toEqual([])
      await pending
    }
  })

  it("登出清空記憶體，切換帳號後只會載入該帳號的對話", async () => {
    const adapter: AxiosAdapter = async (config) => {
      const loggingIn = config.url === "/api/v1/auth/login"
      const username = loggingIn
        ? JSON.parse(String(config.data)).username
        : String(config.headers.get("Authorization")).replace("Bearer ", "")
      return {
        config,
        data: loggingIn
          ? { access_token: username, token_type: "bearer" }
          : { id: username, username, role: "user", tenant_id: "t1" },
        headers: {},
        status: 200,
        statusText: "OK",
      }
    }
    const store = createAuthStore(createApiClient({ adapter }))
    await store.getState().login("first", "fake-password")
    const first = useChatStore.getState().newConversation()
    expect(window.localStorage.getItem("bt-chat-v2:first")).toContain(first)

    store.getState().logout()
    expect(useChatStore.getState()).toMatchObject({ conversations: [], activeId: null })
    await store.getState().login("second", "fake-password")
    expect(useChatStore.getState()).toMatchObject({ conversations: [], activeId: null })
    const second = useChatStore.getState().newConversation()
    expect(window.localStorage.getItem("bt-chat-v2:second")).toContain(second)
    expect(window.localStorage.getItem("bt-chat-v2:second")).not.toContain(first)

    store.getState().logout()
    await store.getState().login("first", "fake-password")
    expect(useChatStore.getState()).toMatchObject({ conversations: [{ id: first }], activeId: first })
    store.getState().logout()
  })
})
