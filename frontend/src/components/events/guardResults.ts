import type { Decision, GuardResultResponse } from "@/api/types"
import type { GuardFinding, GuardResultView } from "@/components/pipeline/GuardResultCard"

function toFinding(value: unknown): GuardFinding[] {
  if (typeof value !== "object" || value == null || Array.isArray(value)) return []
  const finding = value as Record<string, unknown>
  return [{
    entity: typeof finding.entity === "string" ? finding.entity : undefined,
    type: typeof finding.type === "string" ? finding.type : undefined,
    term: typeof finding.term === "string" ? finding.term : typeof finding.rule === "string" ? finding.rule : undefined,
    start: typeof finding.start === "number" && finding.start >= 0 ? finding.start : undefined,
    end: typeof finding.end === "number" && finding.end >= 0 ? finding.end : undefined,
    score: typeof finding.score === "number" ? finding.score : undefined,
  }]
}

export function toCardResult(result: GuardResultResponse): GuardResultView {
  return {
    ...result,
    action: result.action as Decision,
    reasons: result.reasons.filter((reason): reason is string => typeof reason === "string"),
    findings: result.findings.flatMap(toFinding),
  }
}

export function storedRedactions(text: string): GuardFinding[] {
  // 稽核結果的命中位置對應偵測當下的文字，從儲存後的標籤重建顯示位置。
  return Array.from(text.matchAll(/<([A-Z][A-Z_0-9]*)>/g), (match) => ({
    entity: match[1],
    start: match.index,
    end: match.index + match[0].length,
  }))
}

