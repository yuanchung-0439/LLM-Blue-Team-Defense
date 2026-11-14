import axios, { type AxiosInstance } from "axios"
import { create, type StoreApi, type UseBoundStore } from "zustand"

import { apiClient, AUTH_TOKEN_KEY, UNAUTHORIZED_EVENT } from "@/api/client"
import { queryClient } from "@/api/query-client"
import type { CurrentUser, Role, TokenResponse } from "@/api/types"
import { useChatStore } from "@/stores/chat"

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

function clearQueries() {
  void queryClient.cancelQueries()
  queryClient.clear()
}

export function createAuthStore(
  client: AxiosInstance = apiClient,
): UseBoundStore<StoreApi<AuthState>> {
  let attempt = 0

  return create<AuthState>((set, get) => ({
    token: window.localStorage.getItem(AUTH_TOKEN_KEY),
    user: null,
    status: "idle",
    error: null,
    login: async (username, password) => {
      const currentAttempt = ++attempt
      window.localStorage.removeItem(AUTH_TOKEN_KEY)
      useChatStore.getState().setAccount(null)
      set({ token: null, user: null, status: "loading", error: null })
      try {
        const token = (
          await client.post<TokenResponse>("/api/v1/auth/login", { username, password })
        ).data.access_token
        if (currentAttempt !== attempt) throw new Error("登入已取消")
        const user = (await client.get<CurrentUser>("/api/v1/auth/me", {
          headers: { Authorization: `Bearer ${token}` },
        })).data
        if (currentAttempt !== attempt) throw new Error("登入已取消")
        clearQueries()
        window.localStorage.setItem(AUTH_TOKEN_KEY, token)
        useChatStore.getState().setAccount(user.id)
        set({ token, user, status: "authenticated", error: null })
        return user
      } catch (error) {
        if (currentAttempt !== attempt) throw error
        window.localStorage.removeItem(AUTH_TOKEN_KEY)
        clearQueries()
        const message = axios.isAxiosError<{ detail?: string }>(error)
          ? error.response?.data.detail ?? "登入失敗，請確認帳號與密碼"
          : "登入服務暫時無法使用"
        set({ token: null, user: null, status: "anonymous", error: message })
        throw error
      }
    },
    hydrate: async () => {
      const currentAttempt = ++attempt
      if (!get().token) {
        set({ status: "anonymous" })
        return
      }
      set({ status: "loading" })
      try {
        const user = (await client.get<CurrentUser>("/api/v1/auth/me")).data
        if (currentAttempt !== attempt) return
        useChatStore.getState().setAccount(user.id)
        set({ user, status: "authenticated", error: null })
      } catch {
        if (currentAttempt === attempt) get().logout()
      }
    },
    logout: () => {
      attempt++
      window.localStorage.removeItem(AUTH_TOKEN_KEY)
      clearQueries()
      useChatStore.getState().setAccount(null)
      set({ token: null, user: null, status: "anonymous", error: null })
    },
  }))
}

export const useAuthStore = createAuthStore()

window.addEventListener(UNAUTHORIZED_EVENT, () => useAuthStore.getState().logout())
