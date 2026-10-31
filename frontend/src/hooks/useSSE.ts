import { fetchEventSource, type EventSourceMessage } from "@microsoft/fetch-event-source"
import { useEffect, useRef, useState } from "react"

import { AUTH_TOKEN_KEY } from "@/api/client"

export type SSEStatus = "idle" | "connecting" | "open" | "reconnecting" | "closed"

interface UseSSEOptions {
  method?: "GET" | "POST"
  body?: unknown
  headers?: Record<string, string>
  enabled?: boolean
  retryDelayMs?: number
  maxRetryDelayMs?: number
  onMessage?: (message: EventSourceMessage) => void
  onOpen?: (response: Response) => void
  onError?: (error: unknown) => void
}

interface UseSSEResult {
  status: SSEStatus
  error: unknown
  close: () => void
}

export function useSSE(url: string, options: UseSSEOptions = {}): UseSSEResult {
  const {
    method = "GET",
    body,
    headers,
    enabled = true,
    retryDelayMs = 1000,
    maxRetryDelayMs = 15_000,
  } = options
  const [status, setStatus] = useState<SSEStatus>(enabled ? "connecting" : "idle")
  const [error, setError] = useState<unknown>(null)
  const controllerRef = useRef<AbortController | null>(null)
  const callbacksRef = useRef(options)
  callbacksRef.current = options
  const serializedBody = body === undefined ? undefined : JSON.stringify(body)
  const serializedHeaders = JSON.stringify(headers ?? {})

  useEffect(() => {
    if (!enabled) {
      setStatus("idle")
      return
    }

    const controller = new AbortController()
    controllerRef.current?.abort()
    controllerRef.current = controller
    let retry = 0
    let mounted = true
    setStatus("connecting")
    setError(null)

    const requestHeaders: Record<string, string> = JSON.parse(serializedHeaders)
    const token = window.localStorage.getItem(AUTH_TOKEN_KEY)
    if (token) requestHeaders.Authorization = `Bearer ${token}`
    if (serializedBody !== undefined) requestHeaders["Content-Type"] = "application/json"

    void fetchEventSource(url, {
      method,
      headers: requestHeaders,
      body: serializedBody,
      signal: controller.signal,
      openWhenHidden: true,
      async onopen(response) {
        if (!response.ok) throw new Error(`SSE 連線失敗：HTTP ${response.status}`)
        retry = 0
        if (mounted) setStatus("open")
        callbacksRef.current.onOpen?.(response)
      },
      onmessage(message) {
        callbacksRef.current.onMessage?.(message)
      },
      onclose() {
        if (!controller.signal.aborted) throw new Error("SSE 連線已中斷")
      },
      onerror(cause) {
        if (controller.signal.aborted) throw cause
        const delay = Math.min(retryDelayMs * 2 ** retry, maxRetryDelayMs)
        retry += 1
        if (mounted) {
          setError(cause)
          setStatus("reconnecting")
        }
        callbacksRef.current.onError?.(cause)
        return delay
      },
    }).catch((cause: unknown) => {
      if (mounted && !controller.signal.aborted) {
        setError(cause)
        setStatus("closed")
      }
    })

    return () => {
      mounted = false
      controller.abort()
      if (controllerRef.current === controller) controllerRef.current = null
    }
  }, [enabled, maxRetryDelayMs, method, retryDelayMs, serializedBody, serializedHeaders, url])

  return {
    status,
    error,
    close: () => {
      controllerRef.current?.abort()
      controllerRef.current = null
      setStatus("closed")
    },
  }
}
