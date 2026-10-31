import { CheckCircle2, Eraser, Flag, X, XCircle, type LucideIcon } from "lucide-react"
import type { CSSProperties } from "react"

import type { Decision } from "@/api/types"

export interface LiveToastItem {
  id: string
  decision: Decision
  title: string
  message: string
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
  right: "1rem",
  bottom: "1rem",
  zIndex: 50,
  display: "grid",
  gap: ".65rem",
  width: "min(24rem, calc(100vw - 2rem))",
}

export function LiveToast({ items, onDismiss }: LiveToastProps) {
  return (
    <div aria-live="polite" aria-label="即時通知" style={stackStyle}>
      {items.slice(-3).map((item) => {
        const { color, icon: Icon, label } = META[item.decision]
        return (
          <section
            key={item.id}
            role={item.decision === "block" ? "alert" : "status"}
            style={{
              display: "grid",
              gridTemplateColumns: "auto 1fr auto",
              gap: ".7rem",
              alignItems: "start",
              padding: ".85rem",
              border: `1px solid ${color}`,
              borderLeftWidth: ".3rem",
              borderRadius: ".55rem",
              color: "var(--bt-text)",
              background: "var(--bt-surface-raised)",
              boxShadow: "0 .65rem 1.5rem rgb(0 0 0 / 30%)",
            }}
          >
            <Icon aria-hidden="true" color={color} size={20} />
            <div>
              <strong style={{ color }}>{label}</strong>
              <div style={{ fontWeight: 700, marginTop: ".15rem" }}>{item.title}</div>
              <div style={{ color: "var(--bt-muted)", marginTop: ".2rem" }}>{item.message}</div>
            </div>
            {onDismiss ? (
              <button
                type="button"
                aria-label={`關閉 ${item.title}`}
                onClick={() => onDismiss(item.id)}
                style={{ border: 0, color: "var(--bt-muted)", background: "transparent" }}
              >
                <X aria-hidden="true" size={18} />
              </button>
            ) : null}
          </section>
        )
      })}
    </div>
  )
}
