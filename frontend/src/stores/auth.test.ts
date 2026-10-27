import type { AxiosAdapter } from "axios"
import { beforeEach, describe, expect, it } from "vitest"

import { AUTH_TOKEN_KEY, createApiClient } from "@/api/client"
import { createAuthStore } from "@/stores/auth"

describe("auth store", () => {
  beforeEach(() => window.localStorage.clear())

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
})
