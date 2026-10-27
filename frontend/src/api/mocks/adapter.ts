import type { AxiosAdapter, AxiosResponse } from "axios"

const mockUser = {
  id: "00000000-0000-4000-8000-000000000001",
  username: "admin",
  role: "admin",
  tenant_id: "00000000-0000-4000-8000-000000000010",
}

const fixtures: Record<string, unknown> = {
  "GET /api/v1/auth/me": mockUser,
  "GET /api/v1/events/requests": { items: [], total: 0, page: 1, page_size: 50 },
  "GET /api/v1/dashboard/summary": {
    total: 0,
    blocked: 0,
    flagged: 0,
    sanitized: 0,
    allowed: 0,
    block_rate: 0,
  },
  "GET /api/v1/dictionaries": [],
  "GET /api/v1/playground/attack-templates": { categories: [], templates: [] },
}

export const mockAdapter: AxiosAdapter = async (config) => {
  const method = (config.method ?? "get").toUpperCase()
  const path = (config.url ?? "").split("?")[0]
  const key = `${method} ${path}`
  const data =
    key === "POST /api/v1/auth/login"
      ? { access_token: "demo-token", token_type: "bearer" }
      : fixtures[key]
  const found = data !== undefined
  return {
    config,
    data: found ? data : { detail: `VITE_MOCK 尚未定義 ${key}` },
    headers: { "content-type": "application/json" },
    status: found ? 200 : 404,
    statusText: found ? "OK" : "Not Found",
  } satisfies AxiosResponse
}
