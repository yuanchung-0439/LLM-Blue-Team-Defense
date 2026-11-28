import type { Decision, GuardResultResponse } from "@/api/types"
import { TOOL_REASONS } from "@/components/chat/toolLabels"
import type { GuardFinding, GuardResultView } from "@/components/pipeline/GuardResultCard"

const retrievalReasons = new Map([
  ["retrieval_injection", "檢索內容疑似注入"],
  ["embedding_unavailable", "向量服務無法使用"],
])
const citationReasons = new Map([["citation_unknown", "引用不存在的來源"]])
const toolReasons = new Map(Object.entries(TOOL_REASONS))
const formatReasons = new Map([
  ["output_artifact", "移除模板殘留"],
  ["output_unsafe_markup", "移除不安全標記"],
  ["output_url_removed", "移除白名單外網址"],
])
const historyReasons = new Map([
  ["history_injection_removed", "移除歷史中的注入輪次"],
  ["history_pii_masked", "遮罩歷史個資"],
  ["history_truncated", "截斷過長歷史"],
  ["history_system_removed", "移除呼叫端 system 訊息"],
])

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
  const labels = result.guard === "retrieval.search" ? retrievalReasons
    : result.guard === "output.citation" ? citationReasons
      : result.guard === "tool.policy" ? toolReasons
        : result.guard === "output.format" ? formatReasons
          : result.guard === "input.history" ? historyReasons : undefined
  return {
    ...result,
    action: result.action as Decision,
    reasons: result.reasons.filter((reason): reason is string => typeof reason === "string")
      .map((reason) => labels?.get(reason) ?? reason),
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

