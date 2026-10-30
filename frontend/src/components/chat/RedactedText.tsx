import type { GuardFinding } from "@/components/pipeline/GuardResultCard"
import { useAuthStore } from "@/stores/auth"

import "@/components/pipeline/pipeline.css"

interface RedactedTextProps {
  text: string
  findings: GuardFinding[]
  showOriginal?: boolean
  isDemoData?: boolean
}

interface Redaction {
  entity: string
  start: number
  end: number
  score?: number
  method: string
}

function normalizeFindings(text: string, findings: GuardFinding[]): Redaction[] {
  const selected: Redaction[] = []
  const candidates = findings
    .filter(
      (finding): finding is GuardFinding & { start: number; end: number } =>
        typeof finding.start === "number" &&
        typeof finding.end === "number" &&
        finding.start >= 0 &&
        finding.end > finding.start &&
        finding.end <= text.length,
    )
    .sort((left, right) => left.start - right.start || right.end - left.end)

  for (const finding of candidates) {
    if (selected.some((item) => finding.start < item.end && item.start < finding.end)) continue
    selected.push({
      entity: finding.entity ?? finding.type ?? "REDACTED",
      start: finding.start,
      end: finding.end,
      score: typeof finding.score === "number" ? finding.score : undefined,
      method: typeof finding.method === "string" ? finding.method : "規則或模型偵測",
    })
  }
  return selected
}

function tooltip(item: Redaction) {
  const confidence = item.score == null ? "" : ` · 信心 ${Math.round(item.score * 100)}%`
  return `${item.entity} · ${item.method}${confidence}`
}

export function RedactedText({
  text,
  findings,
  showOriginal = false,
  isDemoData = false,
}: RedactedTextProps) {
  const isAdmin = useAuthStore((state) => state.user?.role === "admin")
  const canShowOriginal = showOriginal && isDemoData && isAdmin
  const redactions = normalizeFindings(text, findings)
  const parts: React.ReactNode[] = []
  let cursor = 0

  redactions.forEach((item) => {
    if (item.start > cursor) parts.push(text.slice(cursor, item.start))
    const visible = canShowOriginal ? text.slice(item.start, item.end) : `<${item.entity}>`
    parts.push(
      <mark
        className={`redaction-tag redaction-tag--${item.entity.toLowerCase()}`}
        title={tooltip(item)}
        aria-label={tooltip(item)}
        tabIndex={0}
        key={`${item.start}-${item.end}-${item.entity}`}
      >
        {visible}
      </mark>,
    )
    cursor = item.end
  })
  if (cursor < text.length) parts.push(text.slice(cursor))

  return <span className="redacted-text">{parts}</span>
}
