import { CheckCircle2, Eraser, Flag, XCircle, type LucideIcon } from "lucide-react"

import type { Decision } from "@/api/types"

import "@/components/pipeline/pipeline.css"

type BadgeSize = "sm" | "md" | "lg"

interface DecisionBadgeProps {
  action: Decision
  size?: BadgeSize
}

const DECISIONS: Record<Decision, { icon: LucideIcon; label: string }> = {
  allow: { icon: CheckCircle2, label: "ALLOW" },
  sanitize: { icon: Eraser, label: "SANITIZE" },
  flag: { icon: Flag, label: "FLAG" },
  block: { icon: XCircle, label: "BLOCK" },
}

export function DecisionBadge({ action, size = "md" }: DecisionBadgeProps) {
  const { icon: Icon, label } = DECISIONS[action]
  return (
    <span
      className={`decision-badge decision-badge--${action} decision-badge--${size}`}
      aria-label={`${label} 決策`}
      data-action={action}
    >
      <Icon aria-hidden="true" />
      <span>{label}</span>
    </span>
  )
}
