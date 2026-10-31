import type { Decision } from "@/api/types"
import type { GuardResultView } from "@/components/pipeline/GuardResultCard"

/** PipelineTimeline 的型別與純函式；與元件分檔以符合 react-refresh 規則。 */
export interface TimelineResult extends GuardResultView {
  seq?: number | null
}

export type PlaybackSpeed = 0.5 | 1 | 2 | "instant"
export type StageStatus = "waiting" | "running" | "done" | "skipped"

export const DEFAULT_STAGES = ["input", "dlp", "prompt", "output", "runtime"]

export const STAGE_LABELS: Record<string, string> = {
  input: "① 輸入",
  dlp: "② DLP",
  prompt: "③ 提示詞",
  retrieval: "④ 檢索",
  tool: "⑤ 工具",
  output: "⑥ 輸出",
  memory: "⑦ 記憶",
  runtime: "⑧ 執行期",
}

const SEVERITY: Record<Decision, number> = { allow: 0, sanitize: 1, flag: 2, block: 3 }

export const STATUS_LABELS: Record<StageStatus, string> = {
  waiting: "等待",
  running: "檢查中",
  done: "完成",
  skipped: "略過",
}

export function worst(results: TimelineResult[]): Decision {
  return results.reduce<Decision>(
    (acc, r) => (SEVERITY[r.action] > SEVERITY[acc] ? r.action : acc),
    "allow",
  )
}

export function bySeq(results: TimelineResult[]): TimelineResult[] {
  return results
    .map((r, index) => ({ r, index }))
    .sort((a, b) => (a.r.seq ?? a.index) - (b.r.seq ?? b.index) || a.index - b.index)
    .map(({ r }) => r)
}

/** 依顯示中的結果推算每層狀態（純函式，供測試）。 */
export function stageStatuses(
  stages: string[],
  visible: TimelineResult[],
  { pending, skipped }: { pending: boolean; skipped: string[] },
): Record<string, StageStatus> {
  const reached = stages.map((stage) => visible.some((r) => r.stage === stage))
  const lastReached = reached.lastIndexOf(true)
  const out: Record<string, StageStatus> = {}
  stages.forEach((stage, i) => {
    if (skipped.includes(stage)) out[stage] = "skipped"
    else if (reached[i]) out[stage] = i < lastReached || !pending ? "done" : "running"
    // 尚未收到任何結果時第一層算檢查中；其餘未到達的層要等結果送到才知道已開始
    else out[stage] = pending && lastReached === -1 && i === 0 ? "running" : "waiting"
  })
  return out
}

