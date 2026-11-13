import axios, { type AxiosAdapter, type AxiosInstance } from "axios"

import { mockAdapter } from "@/api/mocks/adapter"

export const AUTH_TOKEN_KEY = "blueteam.access_token"
export const UNAUTHORIZED_EVENT = "blueteam:unauthorized"

interface ClientOptions {
  adapter?: AxiosAdapter
  getToken?: () => string | null
}

function storedToken(): string | null {
  return window.localStorage.getItem(AUTH_TOKEN_KEY)
}

export function createApiClient(options: ClientOptions = {}): AxiosInstance {
  const useMock = import.meta.env.VITE_MOCK === "true"
  const client = axios.create({
    baseURL: import.meta.env.VITE_API_BASE || "",
    adapter: options.adapter ?? (useMock ? mockAdapter : undefined),
    timeout: 30_000,
  })
  const getToken = options.getToken ?? storedToken
  client.interceptors.request.use((config) => {
    const token = getToken()
    if (token && !config.headers.has("Authorization")) {
      config.headers.set("Authorization", `Bearer ${token}`)
    }
    return config
  })
  client.interceptors.response.use(
    (response) => response,
    (error: unknown) => {
      const token = storedToken()
      if (
        token && axios.isAxiosError(error) && error.response?.status === 401
        && error.config?.headers.get("Authorization") === `Bearer ${token}`
      ) {
        window.localStorage.removeItem(AUTH_TOKEN_KEY)
        window.dispatchEvent(new CustomEvent(UNAUTHORIZED_EVENT))
      }
      return Promise.reject(error)
    },
  )
  return client
}

export const apiClient = createApiClient()
