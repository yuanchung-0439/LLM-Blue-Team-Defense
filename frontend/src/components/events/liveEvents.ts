import { createContext, useCallback, useState } from "react"
import { z } from "zod"

import type { LiveToastItem } from "@/components/LiveToast"
import { GUARD_LABELS } from "@/components/policy/schema"
import { useSSE, type SSEStatus } from "@/hooks/useSSE"

import { alertReasonLabel } from "./guardResults"

const eventSchema = z.object({
  request_id: z.string().min(1),
  decision: z.enum(["allow", "sanitize", "flag", "block"]),
  stage: z.string(),
  guard: z.string(),
  category: z.string(),
  severity: z.string(),
})

type LiveEvent = z.infer<typeof eventSchema>

export const LiveEventContext = createContext<{ events: LiveEvent[]; status: SSEStatus }>({
  events: [], status: "idle",
})

const muteKey = "blueteam.alerts.muted"

function parseEvent(data: string): LiveEvent | undefined {
  try {
    const result = eventSchema.safeParse(JSON.parse(data))
    return result.success ? result.data : undefined
  } catch {
    return undefined
  }
}

export function eventPath(id: string) {
  return `/events/${encodeURIComponent(id)}`
}

export function useSecurityAlerts(enabled: boolean) {
  const [events, setEvents] = useState<LiveEvent[]>([])
  const [toasts, setToasts] = useState<LiveToastItem[]>([])
  const [unread, setUnread] = useState(0)
  const [muted, setMuted] = useState(() => {
    try {
      return window.localStorage.getItem(muteKey) === "on"
    } catch {
      return false
    }
  })
  const dismiss = useCallback((id: string) => {
    setToasts((current) => current.filter((item) => item.id !== id))
  }, [])

  function toggleMute() {
    const next = !muted
    setMuted(next)
    if (next) setToasts([])
    try {
      window.localStorage.setItem(muteKey, next ? "on" : "off")
    } catch {
      // 儲存空間無法使用時，本次工作階段仍可靜音。
    }
  }

  const { status } = useSSE("/api/v1/stream/events", {
    enabled,
    onMessage(message) {
      if (!enabled || message.event !== "security_event") return
      const event = parseEvent(message.data)
      if (!event) return

      setEvents((current) => [event, ...current.filter((item) => item.request_id !== event.request_id)].slice(0, 50))
      const blocked = event.decision === "block"
      if (!blocked && event.severity !== "high" && event.severity !== "critical") return
      if (muted) {
        setUnread((count) => count + 1)
        return
      }

      const guard = GUARD_LABELS[event.guard] ?? "安全防護"
      const toast = {
        id: `${event.request_id}:${event.decision}:${event.guard}:${event.category}`,
        decision: event.decision,
        title: `${blocked ? "已攔截" : "高嚴重度"}：${alertReasonLabel(event.guard, event.category) ?? guard}`,
        message: `${guard} · ${new Date().toLocaleTimeString("zh-TW")}`,
        href: eventPath(event.request_id),
        durationMs: 8000,
      }
      setToasts((current) => [...current.filter((item) => item.id !== toast.id), toast].slice(-3))
    },
  })

  return { events, status, toasts, muted, unread, toggleMute, dismiss, clearUnread: () => setUnread(0) }
}
