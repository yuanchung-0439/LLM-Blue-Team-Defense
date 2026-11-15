import { useQueryClient } from "@tanstack/react-query"
import { isAxiosError } from "axios"
import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { Link, useSearchParams } from "react-router-dom"

import { REVIEW_TASKS_KEY, REVIEW_TASKS_PATH, useReviewDecision, useReviewDetail, useReviewTasks } from "@/api/hooks"
import type { ReviewDecision, ReviewDetail, ReviewStatus, ReviewTask, RiskLevel } from "@/api/types"
import { RedactedText } from "@/components/chat/RedactedText"
import { storedRedactions, toCardResult } from "@/components/events/guardResults"
import { PageHeader } from "@/components/layout/PageHeader"
import { GuardResultCard } from "@/components/pipeline/GuardResultCard"
import { useSSE } from "@/hooks/useSSE"

import "./review.css"

const RISK_RANK: Record<RiskLevel, number> = { high: 0, medium: 1, low: 2 }
const RISK_LABEL: Record<RiskLevel, string> = { high: "高風險", medium: "中風險", low: "低風險" }
const STATUS_LABEL: Record<ReviewStatus, string> = {
  pending: "待審", approved: "放行", edited: "修改後送出", rejected: "拒答", reused: "已沿用",
}
const relativeTime = new Intl.RelativeTimeFormat("zh-TW", { numeric: "auto" })
const reviewStream = `${import.meta.env.VITE_API_BASE || ""}${REVIEW_TASKS_PATH}/stream`

function relativeDate(iso: string) {
  const minutes = Math.round((Date.parse(iso) - Date.now()) / 60_000)
  if (Math.abs(minutes) < 60) return relativeTime.format(minutes, "minute")
  if (Math.abs(minutes) < 1_440) return relativeTime.format(Math.round(minutes / 60), "hour")
  return relativeTime.format(Math.round(minutes / 1_440), "day")
}

function reviewParams(id: string) {
  return new URLSearchParams({ task: id })
}

export default function Review() {
  const [status, setStatus] = useState<"pending" | "processed">("pending")
  const [risk, setRisk] = useState<RiskLevel | "">("")
  const [params, setParams] = useSearchParams()
  const queue = useReviewTasks(status, risk || undefined)
  const tasks = useMemo(() => (queue.data?.pages.flatMap(({ items }) => items) ?? []).sort(
    (a, b) => RISK_RANK[a.risk_level] - RISK_RANK[b.risk_level] || Date.parse(a.created_at) - Date.parse(b.created_at),
  ), [queue.data])
  const counts = queue.data?.pages[0]?.counts
  const selectedId = params.get("task") || tasks[0]?.id
  const detail = useReviewDetail(selectedId)
  const [newTasks, setNewTasks] = useState<ReadonlySet<string>>(() => new Set())
  const continueReview = useRef<((id: string) => void) | null>(null)
  const onDecided = useCallback((id: string) => continueReview.current?.(id), [])
  const client = useQueryClient()

  const stream = useSSE(reviewStream, {
    onOpen: () => { void client.invalidateQueries({ queryKey: REVIEW_TASKS_KEY }) },
    onMessage: ({ event, data }) => {
      if ((event !== "review_created" && event !== "review_decided") || !data) return
      const task = JSON.parse(data) as ReviewTask
      if (event === "review_created") setNewTasks((ids) => new Set(ids).add(task.id))
      void client.invalidateQueries({ queryKey: [...REVIEW_TASKS_KEY, "list"] })
      void client.invalidateQueries({ queryKey: [...REVIEW_TASKS_KEY, "detail", task.id] })
    },
  })

  const select = useCallback((id?: string) => {
    setParams(id ? reviewParams(id) : new URLSearchParams(), { replace: true })
  }, [setParams])

  useEffect(() => {
    continueReview.current = (id) => {
      if (selectedId !== id) return
      if (status === "processed") {
        setStatus("pending")
        select()
        return
      }
      const index = tasks.findIndex((task) => task.id === id)
      const next = tasks[index + 1]?.id ?? tasks.find((task) => task.id !== id)?.id
      select(next)
    }
    return () => { continueReview.current = null }
  }, [select, selectedId, status, tasks])

  useEffect(() => {
    function navigate(event: KeyboardEvent) {
      if (ignoreShortcut(event)) return
      const key = event.key.toLowerCase()
      if (key !== "j" && key !== "k") return
      const index = tasks.findIndex((task) => task.id === selectedId)
      const next = tasks[index + (key === "j" ? 1 : -1)]
      if (next) {
        event.preventDefault()
        setParams(reviewParams(next.id), { replace: true })
      }
    }
    window.addEventListener("keydown", navigate)
    return () => window.removeEventListener("keydown", navigate)
  }, [selectedId, setParams, tasks])

  return (
    <section className="review-page" aria-labelledby="review-title">
      <PageHeader id="review-title" kicker="監控" title="待審佇列" actions={
        <p className="review-counts">待審 {counts?.pending ?? "—"} 筆 · 高風險待審 {counts?.pending_high ?? "—"} 筆</p>
      } />
      {stream.status === "reconnecting" && <p role="status">即時更新連線中斷，重試中</p>}
      <div className="review-layout">
        <section className="card review-panel" aria-label="任務清單">
          <div className="review-filters">
            <label>狀態
              <select value={status} onChange={(event) => {
                setStatus(event.target.value === "processed" ? "processed" : "pending")
                select()
              }}>
                <option value="pending">待審</option>
                <option value="processed">已處理</option>
              </select>
            </label>
            <label>風險
              <select value={risk} onChange={(event) => { setRisk(event.target.value as typeof risk); select() }}>
                <option value="">全部</option>
                <option value="high">高風險</option>
                <option value="medium">中風險</option>
                <option value="low">低風險</option>
              </select>
            </label>
          </div>
          {queue.isPending && <p role="status">正在載入任務…</p>}
          {queue.isError && <p role="alert">無法載入任務 <button type="button" onClick={() => void queue.refetch()}>重試</button></p>}
          {queue.isSuccess && !tasks.length && <p>沒有符合條件的任務</p>}
          <p className="review-shortcuts"><kbd>J</kbd> 下一筆 · <kbd>K</kbd> 上一筆</p>
          <ul className="review-list" aria-label="審查任務">
            {tasks.map((task) => (
              <li key={task.id}>
                <button type="button" aria-current={task.id === selectedId ? "true" : undefined}
                        className={newTasks.has(task.id) ? "review-row--new" : undefined}
                        onClick={() => select(task.id)}>
                  <span className="review-row-heading">
                    <span className={`review-risk review-risk--${task.risk_level}`}>{RISK_LABEL[task.risk_level]}</span>
                    <span>{task.mode === "hold" ? "事前審" : "事後審"}</span>
                    <time dateTime={task.created_at} title={new Date(task.created_at).toLocaleString("zh-TW")}>
                      {relativeDate(task.created_at)}
                    </time>
                  </span>
                  <strong>{task.username || task.user_id || "API 金鑰"}</strong>
                  <small>{task.triggered.map(({ guard }) => guard).join("、") || "未觸發 Guard"}</small>
                </button>
              </li>
            ))}
          </ul>
          {queue.hasNextPage && (
            <button type="button" className="button-secondary" disabled={queue.isFetching}
                    onClick={() => void queue.fetchNextPage()}>
              {queue.isFetchingNextPage ? "載入中…" : "載入更多"}
            </button>
          )}
        </section>
        {selectedId && (
          <section className="card review-panel" aria-label="審查詳情">
            {detail.isPending && <p role="status">正在載入審查詳情…</p>}
            {detail.isError && <p role="alert">無法載入審查詳情 <button type="button" onClick={() => void detail.refetch()}>重試</button></p>}
            {detail.data && <ReviewDetails key={detail.data.id} task={detail.data} onDecided={onDecided} />}
          </section>
        )}
      </div>
    </section>
  )
}

function ignoreShortcut(event: KeyboardEvent) {
  const editable = "input, textarea, select, [contenteditable]:not([contenteditable='false']), [role='textbox']"
  return event.defaultPrevented || event.repeat || event.ctrlKey || event.metaKey || event.altKey
    || event.isComposing || (event.target instanceof Element && Boolean(event.target.closest(editable)))
    || Boolean(document.activeElement?.closest(editable))
}

function ReviewDetails({ task, onDecided }: { task: ReviewDetail; onDecided: (id: string) => void }) {
  const decide = useReviewDecision()
  const [editing, setEditing] = useState(false)
  const [reply, setReply] = useState(task.draft_reply ?? "")
  const [comment, setComment] = useState("")
  const submitting = useRef(false)

  const { mutateAsync } = decide
  const submit = useCallback(async (action: ReviewDecision["action"]) => {
    if (submitting.current || task.status !== "pending") return
    submitting.current = true
    const note = comment.trim() || null
    const decision: ReviewDecision = action === "edit" ? { action, reply, comment: note } : { action, reply: null, comment: note }
    try {
      await mutateAsync({ id: task.id, decision })
      onDecided(task.id)
    } catch {
      // 由表單顯示錯誤。
    } finally {
      submitting.current = false
    }
  }, [comment, mutateAsync, onDecided, reply, task.id, task.status])

  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      if (task.status !== "pending" || ignoreShortcut(event) || submitting.current) return
      const key = event.key.toLowerCase()
      if (key === "e") {
        event.preventDefault()
        setEditing(true)
      } else if (key === "t" || key === "r") {
        event.preventDefault()
        void submit(key === "t" ? "approve" : "reject")
      }
    }

    window.addEventListener("keydown", shortcut)
    return () => window.removeEventListener("keydown", shortcut)
  }, [submit, task.status])

  return (
    <>
      <div className="review-detail-heading">
        <h2 className="section-title">審查詳情</h2>
        <span>{STATUS_LABEL[task.status]}</span>
      </div>
      <section>
        <h3>遮罩後的使用者訊息</h3>
        <div className="review-text">
          <RedactedText text={task.user_message} findings={storedRedactions(task.user_message)} />
        </div>
      </section>
      <section>
        <h3>模型回覆草稿</h3>
        <p className="review-text">{task.draft_reply ?? "沒有草稿"}</p>
      </section>
      <section>
        <h3>建議處置</h3>
        <p className="review-suggested">{task.suggested_action === "approve" ? "放行" : "拒答"}</p>
        {task.reasons.length > 0 && <>
          <h4 className="review-reasons-title">判斷依據</h4>
          <ul className="review-reasons">
            {task.reasons.map((reason, index) => <li key={index}><code>{reason}</code></li>)}
          </ul>
        </>}
      </section>
      <section className="review-guards" aria-label="Guard 判定明細">
        <h3>各層判斷</h3>
        {task.guard_results.length === 0 && <p>目前沒有 Guard 判斷資料</p>}
        {task.guard_results.map((result) => <GuardResultCard key={result.seq} result={toCardResult(result)} />)}
      </section>
      {decide.isError && <p role="alert">
        {isAxiosError(decide.error) && decide.error.response?.status === 409
          ? "這筆任務已由其他審查者處理"
          : "無法送出審查決定，請重試"}
      </p>}
      {task.status === "pending" ? (
        <form className="review-decision" onSubmit={(event) => { event.preventDefault(); if (editing) void submit("edit") }}>
          <fieldset disabled={decide.isPending}>
            <label>備註
              <textarea rows={2} maxLength={2000} value={comment} onChange={(event) => setComment(event.target.value)} />
            </label>
            {editing ? (
              <>
                <label>修改回覆
                  <textarea autoFocus rows={6} value={reply} onChange={(event) => setReply(event.target.value)} />
                </label>
                <div className="review-actions">
                  <button type="submit" className="button-primary">送出修改</button>
                  <button type="button" className="button-secondary" onClick={() => setEditing(false)}>取消</button>
                </div>
              </>
            ) : (
              <div className="review-actions">
                <button type="button" className="button-primary" aria-keyshortcuts="T" onClick={() => void submit("approve")}>放行 <kbd>T</kbd></button>
                <button type="button" className="button-secondary" aria-keyshortcuts="E" onClick={() => setEditing(true)}>修改 <kbd>E</kbd></button>
                <button type="button" className="button-secondary" aria-keyshortcuts="R" onClick={() => void submit("reject")}>拒答 <kbd>R</kbd></button>
              </div>
            )}
          </fieldset>
        </form>
      ) : (
        <section>
          <h3>最終回覆</h3>
          <p className="review-text">{task.final_reply ?? "沒有回覆"}</p>
          <dl className="review-resolution">
            <div><dt>審查者</dt><dd>{task.reviewer ?? "—"}</dd></div>
            <div><dt>審查時間</dt><dd>{task.decided_at ? <time dateTime={task.decided_at}>{new Date(task.decided_at).toLocaleString("zh-TW")}</time> : "—"}</dd></div>
            <div><dt>備註</dt><dd>{task.comment ?? "—"}</dd></div>
          </dl>
          {task.reused_from && <Link to={{ search: reviewParams(task.reused_from).toString() }}>
            沿用審查結果 #{task.reused_from.slice(0, 8)}
          </Link>}
        </section>
      )}
    </>
  )
}
