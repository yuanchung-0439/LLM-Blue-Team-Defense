import axios, { type AxiosInstance } from "axios"
import { create, type StoreApi, type UseBoundStore } from "zustand"

import { apiClient, AUTH_TOKEN_KEY, UNAUTHORIZED_EVENT } from "@/api/client"
import type { CurrentUser, Role, TokenResponse } from "@/api/types"

type AuthStatus = "idle" | "loading" | "authenticated" | "anonymous"

interface AuthState {
  token: string | null
  user: CurrentUser | null
  status: AuthStatus
  error: string | null
  login: (username: string, password: string) => Promise<CurrentUser>
  hydrate: () => Promise<void>
  logout: () => void
}

export function homeForRole(role: Role): "/chat" | "/dashboard" {
  return role === "user" ? "/chat" : "/dashboard"
}

export function createAuthStore(
  client: AxiosInstance = apiClient,
): UseBoundStore<StoreApi<AuthState>> {
  return create<AuthState>((set, get) => ({
    token: window.localStorage.getItem(AUTH_TOKEN_KEY),
    user: null,
    status: "idle",
    error: null,
    login: async (username, password) => {
      set({ status: "loading", error: null })
      try {
        const token = (
          await client.post<TokenResponse>("/api/v1/auth/login", { username, password })
        ).data.access_token
        window.localStorage.setItem(AUTH_TOKEN_KEY, token)
        set({ token })
        const user = (await client.get<CurrentUser>("/api/v1/auth/me")).data
        set({ user, status: "authenticated", error: null })
        return user
      } catch (error) {
        window.localStorage.removeItem(AUTH_TOKEN_KEY)
        const message = axios.isAxiosError<{ detail?: string }>(error)
          ? error.response?.data.detail ?? "登入失敗，請確認帳號與密碼"
          : "登入服務暫時無法使用"
        set({ token: null, user: null, status: "anonymous", error: message })
        throw error
      }
    },
    hydrate: async () => {
      if (!get().token) {
        set({ status: "anonymous" })
        return
      }
      set({ status: "loading" })
      try {
        const user = (await client.get<CurrentUser>("/api/v1/auth/me")).data
        set({ user, status: "authenticated", error: null })
      } catch {
        get().logout()
      }
    },
    logout: () => {
      window.localStorage.removeItem(AUTH_TOKEN_KEY)
      set({ token: null, user: null, status: "anonymous", error: null })
    },
  }))
}

export const useAuthStore = createAuthStore()

window.addEventListener(UNAUTHORIZED_EVENT, () => useAuthStore.getState().logout())
