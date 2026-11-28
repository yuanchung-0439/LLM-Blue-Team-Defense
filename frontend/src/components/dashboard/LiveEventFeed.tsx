import { ChevronRight, Radio } from "lucide-react"
import { useContext } from "react"
import { Link } from "react-router-dom"

import { eventPath, LiveEventContext } from "@/components/events/liveEvents"
import { DecisionBadge } from "@/components/pipeline/DecisionBadge"
import type { SSEStatus } from "@/hooks/useSSE"

const connectionLabel: Record<SSEStatus, string> = {
  idle: "尚未連線",
  connecting: "正在連線…",
  open: "已連線",
  reconnecting: "連線中斷，重試中",
  closed: "連線已關閉",
}

export function LiveEventFeed() {
  const { events, status } = useContext(LiveEventContext)

  return (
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
              <Link to={eventPath(event.request_id)}>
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
  )
}
