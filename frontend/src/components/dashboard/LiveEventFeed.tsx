import { ChevronRight, Radio } from "lucide-react"
import { useState } from "react"
import { Link } from "react-router-dom"
import { z } from "zod"

import { LiveToast, type LiveToastItem } from "@/components/LiveToast"
import { DecisionBadge } from "@/components/pipeline/DecisionBadge"
import { useSSE, type SSEStatus } from "@/hooks/useSSE"

const eventSchema = z.object({
  request_id: z.string().min(1),
  decision: z.enum(["allow", "sanitize", "flag", "block"]),
  stage: z.string(),
  guard: z.string(),
  category: z.string(),
  severity: z.string(),
})

type LiveEvent = z.infer<typeof eventSchema>

const connectionLabel: Record<SSEStatus, string> = {
  idle: "尚未連線",
  connecting: "正在連線…",
  open: "已連線",
  reconnecting: "連線中斷，重試中",
  closed: "連線已關閉",
}

function parseEvent(data: string): LiveEvent | undefined {
  try {
    const result = eventSchema.safeParse(JSON.parse(data))
    return result.success ? result.data : undefined
  } catch {
    return undefined
  }
}

export function LiveEventFeed() {
  const [events, setEvents] = useState<LiveEvent[]>([])
  const [toasts, setToasts] = useState<LiveToastItem[]>([])
  const { status } = useSSE("/api/v1/stream/events", {
    onMessage(message) {
      if (message.event !== "security_event") return
      const event = parseEvent(message.data)
      if (!event) return

      setEvents((current) => [event, ...current.filter((item) => item.request_id !== event.request_id)].slice(0, 50))
      if (event.severity === "high") {
        const toast = {
          id: event.request_id,
          decision: event.decision,
          title: "高嚴重度事件",
          message: `${event.category} · ${event.guard}`,
        }
        setToasts((current) => [...current.filter((item) => item.id !== toast.id), toast].slice(-3))
      }
    },
  })

  return (
    <>
      <section className="card dashboard-panel dashboard-feed" aria-labelledby="dashboard-events">
        <header>
          <h2 className="section-title" id="dashboard-events">即時事件</h2>
          <p className="dashboard-connection" data-status={status} role="status">
            <Radio size={15} aria-hidden="true" />{connectionLabel[status]}
          </p>
        </header>
        {events.length ? (
          <ul className="dashboard-events">
            {events.map((event) => (
              <li key={event.request_id}>
                <Link to={`/events/${encodeURIComponent(event.request_id)}`}>
                  <span className="dashboard-event-details">
                    <strong>{event.category}</strong>
                    <small>{event.stage} · {event.guard}</small>
                  </span>
                  <DecisionBadge action={event.decision} size="sm" />
                  <ChevronRight size={16} aria-hidden="true" />
                </Link>
              </li>
            ))}
          </ul>
        ) : <p className="dashboard-muted">尚未收到事件</p>}
      </section>
      <LiveToast items={toasts} onDismiss={(id) => setToasts((current) => current.filter((item) => item.id !== id))} />
    </>
  )
}
