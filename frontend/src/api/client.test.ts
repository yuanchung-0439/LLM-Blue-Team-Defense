import { AxiosError, type AxiosAdapter, type AxiosResponse } from "axios"
import { describe, expect, it } from "vitest"

import { AUTH_TOKEN_KEY, createApiClient } from "@/api/client"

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

  it("前一個帳號的查詢延遲收到 401 時保留目前帳號的憑證", async () => {
    let requestStarted: (reject: () => void) => void = () => undefined
    const started = new Promise<() => void>((resolve) => { requestStarted = resolve })
    const adapter: AxiosAdapter = (config) => new Promise((_, reject) => {
      requestStarted(() => reject(new AxiosError("未授權", undefined, config, undefined, {
        config, data: {}, headers: {}, status: 401, statusText: "Unauthorized",
      })))
    })
    const client = createApiClient({ adapter })
    window.localStorage.setItem(AUTH_TOKEN_KEY, "previous-jwt")
    try {
      const pending = client.get("/api/v1/events/requests")
      const rejectRequest = await started
      window.localStorage.setItem(AUTH_TOKEN_KEY, "current-jwt")
      rejectRequest()

      await expect(pending).rejects.toMatchObject({ response: { status: 401 } })
      expect(window.localStorage.getItem(AUTH_TOKEN_KEY)).toBe("current-jwt")
    } finally {
      window.localStorage.removeItem(AUTH_TOKEN_KEY)
    }
  })
})
