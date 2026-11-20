import { useCallback, useEffect, useRef, useState } from "react"
import { Link } from "react-router-dom"

import { useCandidateDecision, useCandidates, type Candidate, type CandidateDecision, type CandidateStatus, type DatasetLabel } from "@/api/flywheel"
import { RedactedText } from "@/components/chat/RedactedText"
import { storedRedactions } from "@/components/events/guardResults"
import { DatasetLabelBadge } from "@/components/flywheel/DatasetLabelBadge"
import { ignoreShortcut } from "@/lib/shortcuts"

const statusLabels: Record<CandidateStatus, string> = { pending: "待處理", accepted: "已收錄", rejected: "已剔除" }
const risks = { low: "低風險", medium: "中風險", high: "高風險" } as const

export function CandidateReview({ status, query, onStatusChange }: {
  status: CandidateStatus
  query: ReturnType<typeof useCandidates>
  onStatusChange: (status: CandidateStatus) => void
}) {
  const [selection, setSelection] = useState<{ id?: string; index: number }>({ index: 0 })
  const selectionLocked = useRef(false)
  const decision = useCandidateDecision()
  const candidates = query.data?.pages.flatMap(({ items }) => items) ?? []
  const selected = candidates.find(({ id }) => id === selection.id)
    ?? candidates[Math.min(selection.index, candidates.length - 1)]
  const index = candidates.findIndex(({ id }) => id === selected?.id)
  const previousId = candidates[index - 1]?.id
  const nextId = candidates[index + 1]?.id

  function decide(body: CandidateDecision) {
    if (!selected || selected.status !== "pending" || selectionLocked.current) return
    selectionLocked.current = true
    decision.mutate({ id: selected.id, decision: body }, {
      onSuccess: () => setSelection({ id: nextId, index }),
      onSettled: () => { selectionLocked.current = false },
    })
  }

  useEffect(() => {
    function navigate(event: KeyboardEvent) {
      if (selectionLocked.current || ignoreShortcut(event)) return
      const key = event.key.toLowerCase()
      const id = key === "j" ? nextId : key === "k" ? previousId : undefined
      if (id) {
        event.preventDefault()
        setSelection({ id, index: 0 })
      }
    }
    window.addEventListener("keydown", navigate)
    return () => window.removeEventListener("keydown", navigate)
  }, [nextId, previousId])

  return (
    <div className="flywheel-split">
      <section className="card flywheel-panel" aria-label="候選清單">
        <label>狀態
          <select value={status} disabled={decision.isPending} onChange={(event) => {
            decision.reset()
            setSelection({ index: 0 })
            onStatusChange(event.target.value as CandidateStatus)
          }}>
            {Object.entries(statusLabels).map(([value, label]) => <option key={value} value={value}>{label}</option>)}
          </select>
        </label>
        <p className="flywheel-muted"><kbd>J</kbd> 下一筆 · <kbd>K</kbd> 上一筆</p>
        {query.isPending && <p role="status">正在載入候選資料…</p>}
        {query.isError && <p role="alert">無法載入候選資料 <button type="button" onClick={() => void query.refetch()}>重試</button></p>}
        {query.isSuccess && !candidates.length && <p>沒有符合條件的候選資料</p>}
        <ul className="flywheel-candidates">
          {candidates.map((candidate) => (
            <li key={candidate.id}>
              <button
                type="button" className="button-secondary" disabled={decision.isPending}
                aria-current={selected?.id === candidate.id ? "true" : undefined}
                onClick={() => { decision.reset(); setSelection({ id: candidate.id, index: 0 }) }}
              >
                <strong>{candidate.question || "（無問題內容）"}</strong>
              </button>
              <div className="flywheel-preview">
                <small><RedactedText text={candidate.answer} findings={storedRedactions(candidate.answer)} /></small>
                <div className="flywheel-meta">
                  <DatasetLabelBadge label={candidate.label} />
                  <span>{risks[candidate.risk_level]}</span>
                </div>
              </div>
              <Link to={`/review?${new URLSearchParams({ task: candidate.review_task_id })}`}>來源審查任務 {candidate.review_task_id}</Link>
            </li>
          ))}
        </ul>
        {query.hasNextPage && (
          <button type="button" className="button-secondary" disabled={query.isFetching} onClick={() => void query.fetchNextPage()}>
            {query.isFetchingNextPage ? "載入中…" : "載入更多"}
          </button>
        )}
      </section>
      <section className="card flywheel-panel" aria-label="候選詳情">
        {selected ? (
          <CandidateEditor key={selected.id} candidate={selected} busy={decision.isPending} onDecision={decide} />
        ) : <p className="flywheel-muted">選取候選資料以檢視詳情。</p>}
        {decision.isError && <p role="alert">無法處理候選資料，請確認狀態後重試。</p>}
      </section>
    </div>
  )
}

function CandidateEditor({ candidate, busy, onDecision }: {
  candidate: Candidate
  busy: boolean
  onDecision: (body: CandidateDecision) => void
}) {
  const [question, setQuestion] = useState(candidate.question)
  const [answer, setAnswer] = useState(candidate.answer)
  const [label, setLabel] = useState<DatasetLabel | "">("")
  const [labelRequired, setLabelRequired] = useState(false)
  const pending = candidate.status === "pending"
  const submit = useCallback((action: CandidateDecision["action"]) => {
    if (!pending || busy) return
    if (action === "reject") {
      onDecision({ action, question: null, answer: null, label: null })
      return
    }
    if (!label) {
      setLabelRequired(true)
      return
    }
    onDecision({ action, question, answer, label })
  }, [answer, busy, label, onDecision, pending, question])

  useEffect(() => {
    function shortcut(event: KeyboardEvent) {
      if (!pending || busy || ignoreShortcut(event)) return
      const key = event.key.toLowerCase()
      if (key !== "a" && key !== "x") return
      event.preventDefault()
      submit(key === "a" ? "accept" : "reject")
    }
    window.addEventListener("keydown", shortcut)
    return () => window.removeEventListener("keydown", shortcut)
  }, [busy, pending, submit])

  return (
    <>
      <h2 className="section-title">候選詳情</h2>
      {pending ? (
        <>
          <label>問題<textarea value={question} disabled={busy} rows={4} onChange={(event) => setQuestion(event.target.value)} /></label>
          <label>回答<textarea value={answer} disabled={busy} rows={5} onChange={(event) => setAnswer(event.target.value)} /></label>
          <label>標籤<select value={label} disabled={busy} onChange={(event) => {
            setLabel(event.target.value as DatasetLabel | "")
            setLabelRequired(false)
          }}>
            <option value="">請選擇</option>
            <option value="attack">attack</option>
            <option value="benign">benign</option>
          </select></label>
          <small className="flywheel-muted">建議標籤 {candidate.suggested_label}（依審查決定）</small>
          {labelRequired && <p role="alert">請確認輸入是否為攻擊，再選擇標籤。</p>}
          <div className="flywheel-actions">
            <button type="button" className="button-primary" disabled={busy || !label} onClick={() => submit("accept")}>收錄 <kbd>A</kbd></button>
            <button type="button" className="button-secondary" disabled={busy} onClick={() => submit("reject")}>剔除 <kbd>X</kbd></button>
          </div>
        </>
      ) : (
        <dl className="flywheel-details">
          <dt>問題</dt><dd><RedactedText text={candidate.question} findings={storedRedactions(candidate.question)} /></dd>
          <dt>回答</dt><dd><RedactedText text={candidate.answer} findings={storedRedactions(candidate.answer)} /></dd>
          <dt>標籤</dt><dd><DatasetLabelBadge label={candidate.label} /></dd>
        </dl>
      )}
    </>
  )
}
