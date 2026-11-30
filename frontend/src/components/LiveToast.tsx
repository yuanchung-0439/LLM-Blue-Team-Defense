import { CheckCircle2, Eraser, Flag, X, XCircle, type LucideIcon } from "lucide-react"
import { useEffect, type CSSProperties } from "react"
import { Link } from "react-router-dom"

import type { Decision } from "@/api/types"

export interface LiveToastItem {
  id: string
  decision: Decision
  title: string
  message: string
  href?: string
  durationMs?: number
}

interface LiveToastProps {
  items: LiveToastItem[]
  onDismiss?: (id: string) => void
}

const META: Record<Decision, { color: string; icon: LucideIcon; label: string }> = {
  allow: { color: "var(--decision-allow)", icon: CheckCircle2, label: "ALLOW" },
  sanitize: { color: "var(--decision-sanitize)", icon: Eraser, label: "SANITIZE" },
  flag: { color: "var(--decision-flag)", icon: Flag, label: "FLAG" },
  block: { color: "var(--decision-block)", icon: XCircle, label: "BLOCK" },
}

const stackStyle: CSSProperties = {
  position: "fixed",
  top: "5rem",
  right: "1.25rem",
  zIndex: 50,
  display: "grid",
  gap: ".65rem",
  width: "min(24rem, calc(100vw - 2rem))",
}

function Toast({ item, onDismiss }: { item: LiveToastItem; onDismiss: LiveToastProps["onDismiss"] }) {
  const { id, decision, title, message, href, durationMs } = item
  const { color, icon: Icon, label } = META[decision]
  useEffect(() => {
    if (durationMs === undefined || !onDismiss) return
    const timer = window.setTimeout(() => onDismiss(id), durationMs)
    return () => window.clearTimeout(timer)
  }, [id, durationMs, onDismiss])

  const details = <>
    <strong style={{ color }}>{label}</strong>
    <div style={{ fontWeight: 700, marginTop: ".15rem" }}>{title}</div>
    <div style={{ color: "var(--bt-muted)", marginTop: ".2rem" }}>{message}</div>
  </>

  return (
    <section
      role={decision === "block" ? "alert" : "status"}
      style={{
        display: "grid",
        gridTemplateColumns: "auto 1fr auto",
        gap: ".7rem",
        alignItems: "start",
        padding: ".85rem",
        border: "1px solid var(--bt-border)",
        borderLeft: `3px solid ${color}`,
        borderRadius: "10px",
        color: "var(--bt-text)",
        background: "var(--bt-surface-raised)",
        boxShadow: "0 12px 28px rgb(1 4 9 / 55%)",
      }}
    >
      <Icon aria-hidden="true" color={color} size={20} />
      {href
        ? <Link to={href} className="live-toast__details" onClick={() => onDismiss?.(id)}>{details}</Link>
        : <div>{details}</div>}
      {onDismiss && (
        <button
          type="button"
          aria-label={`關閉 ${title}`}
          onClick={() => onDismiss(id)}
          style={{ border: 0, color: "var(--bt-muted)", background: "transparent" }}
        >
          <X aria-hidden="true" size={18} />
        </button>
      )}
    </section>
  )
}

export function LiveToast({ items, onDismiss }: LiveToastProps) {
  return (
    <div aria-live="polite" aria-label="即時通知" style={stackStyle}>
      {items.slice(-3).map((item) => <Toast key={item.id} item={item} onDismiss={onDismiss} />)}
    </div>
  )
}
