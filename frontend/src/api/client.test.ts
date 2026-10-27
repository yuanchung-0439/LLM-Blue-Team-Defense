import type { AxiosAdapter, AxiosResponse } from "axios"
import { describe, expect, it } from "vitest"

import { createApiClient } from "@/api/client"

describe("API client", () => {
  it("在請求附加 JWT Bearer header", async () => {
    let authorization: unknown
    const adapter: AxiosAdapter = async (config) => {
      authorization = config.headers.get("Authorization")
      return {
        config,
        data: { ok: true },
        headers: {},
        status: 200,
        statusText: "OK",
      } satisfies AxiosResponse
    }
    const client = createApiClient({ adapter, getToken: () => "fake-jwt" })

    await client.get("/health")

    expect(authorization).toBe("Bearer fake-jwt")
  })

  it("沒有 token 時不送 Authorization header", async () => {
    let authorization: unknown
    const adapter: AxiosAdapter = async (config) => {
      authorization = config.headers.get("Authorization")
      return { config, data: {}, headers: {}, status: 200, statusText: "OK" }
    }
    const client = createApiClient({ adapter, getToken: () => null })

    await client.get("/health")

    expect(authorization).toBeUndefined()
  })
})
