import { ChevronDown, ChevronRight, Circle, Loader2, MinusCircle } from "lucide-react"
import { useEffect, useMemo, useState } from "react"

import { DecisionBadge } from "@/components/pipeline/DecisionBadge"
import { GuardResultCard } from "@/components/pipeline/GuardResultCard"
import {
  DEFAULT_STAGES,
  STAGE_LABELS,
  STATUS_LABELS,
  bySeq,
  stageStatuses,
  worst,
  type PlaybackSpeed,
  type StageStatus,
  type TimelineResult,
} from "@/components/pipeline/timeline"

import "@/components/pipeline/pipeline.css"

/** docs/10 §4.2：演練台 / 事件詳情共用的逐層時間軸。gantt 版留 v0.2，目前一律 list。 */
interface PipelineTimelineProps {
  results: TimelineResult[]
  /** true：結果仍在 SSE 串流中，逐筆以動畫加入；false：已完成，播完剩餘結果即停 */
  streaming?: boolean
  playbackSpeed?: PlaybackSpeed
  /** fail_fast 被擋後未執行的層（後端 `Decision.skipped` / SSE `done.skipped`） */
  skippedStages?: string[]
  stages?: string[]
  variant?: "list" | "gantt"
  /** 1x 速度下每筆結果最短顯示時間（ms），讓觀眾看得到逐層推進 */
  minStepMs?: number
}

export function PipelineTimeline({
  results,
  streaming = false,
  playbackSpeed = 1,
  skippedStages = [],
  stages = DEFAULT_STAGES,
  minStepMs = 350,
}: PipelineTimelineProps) {
  const ordered = useMemo(() => bySeq(results), [results])
  const [shown, setShown] = useState(playbackSpeed === "instant" ? ordered.length : 0)
  const [openStages, setOpenStages] = useState<Record<string, boolean>>({})
  const [openGuard, setOpenGuard] = useState<string | null>(null)

  const total = ordered.length
  const visibleCount = playbackSpeed === "instant" ? total : Math.min(shown, total)

  useEffect(() => {
    if (playbackSpeed === "instant" || shown >= total) return
    const timer = window.setTimeout(() => setShown((n) => n + 1), minStepMs / playbackSpeed)
    return () => window.clearTimeout(timer)
  }, [playbackSpeed, shown, total, minStepMs])

  useEffect(() => {
    if (total < shown) setShown(total) // 新的一次演練（results 被清空）
  }, [total, shown])

  const visible = ordered.slice(0, visibleCount)
  const pending = streaming || visibleCount < total
  // 被擋之後的層只有在播放完畢才標示略過，避免動畫途中提前劇透
  const skipped = pending ? [] : skippedStages
  const statuses = stageStatuses(stages, visible, { pending, skipped })

  return (
    <ol className="pipeline-timeline" aria-label="防禦管線時間軸">
      {stages.map((stage) => {
        const rows = visible.filter((r) => r.stage === stage)
        const status = statuses[stage]
        const decision = rows.length ? worst(rows) : null
        const open = openStages[stage] ?? decision === "block"
        const label = STAGE_LABELS[stage] ?? stage
        const latency = rows.reduce((sum, r) => sum + r.latency_ms, 0)
        return (
          <li
            key={stage}
            className={[
              "pipeline-stage",
              `pipeline-stage--${status}`,
              decision === "block" && status === "done" ? "pipeline-stage--blocked" : "",
            ].join(" ")}
            data-stage={stage}
            data-status={status}
          >
            <button
              type="button"
              className="pipeline-stage__row"
              aria-expanded={rows.length > 0 ? open : undefined}
              disabled={rows.length === 0}
              onClick={() => setOpenStages((s) => ({ ...s, [stage]: !open }))}
            >
              <StatusIcon status={status} />
              <span className="pipeline-stage__name">{label}</span>
              <span className="pipeline-stage__meta">
                {status === "done" && rows.length > 0
                  ? `${rows.length} 個 Guard · ${latency.toFixed(0)} ms`
                  : STATUS_LABELS[status]}
              </span>
              {status === "done" && decision ? <DecisionBadge action={decision} size="sm" /> : null}
              {rows.length > 0 ? (open ? <ChevronDown aria-hidden /> : <ChevronRight aria-hidden />) : null}
            </button>
            {open && rows.length > 0 ? (
              <ul className="pipeline-stage__guards">
                {rows.map((r) => {
                  const key = `${r.guard}-${r.seq ?? ""}`
                  const guardOpen = openGuard === key
                  return (
                    <li key={key}>
                      <button
                        type="button"
                        className="pipeline-guard__row"
                        aria-expanded={guardOpen}
                        onClick={() => setOpenGuard(guardOpen ? null : key)}
                      >
                        <span className="pipeline-guard__name">{r.guard}</span>
                        <span className="pipeline-guard__latency">{r.latency_ms.toFixed(1)} ms</span>
                        <DecisionBadge action={r.action} size="sm" />
                      </button>
                      {guardOpen ? <GuardResultCard result={r} /> : null}
                    </li>
                  )
                })}
              </ul>
            ) : null}
          </li>
        )
      })}
    </ol>
  )
}

function StatusIcon({ status }: { status: StageStatus }) {
  if (status === "running") return <Loader2 className="pipeline-stage__spin" aria-label="檢查中" />
  if (status === "skipped") return <MinusCircle aria-label="略過" />
  return <Circle aria-label={STATUS_LABELS[status]} />
}
