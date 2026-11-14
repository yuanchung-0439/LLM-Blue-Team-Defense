import { isAxiosError } from "axios"
import { Link, useLocation, useParams } from "react-router-dom"

import { useRequestDetail } from "@/api/hooks"
import type { Decision, GuardResultResponse } from "@/api/types"
import { PageHeader } from "@/components/layout/PageHeader"
import { RedactedText } from "@/components/chat/RedactedText"
import { GuardGantt } from "@/components/events/GuardGantt"
import { DecisionBadge } from "@/components/pipeline/DecisionBadge"
import { GuardResultCard, type GuardFinding, type GuardResultView } from "@/components/pipeline/GuardResultCard"

import "./events.css"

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

function toCardResult(result: GuardResultResponse): GuardResultView {
  return {
    ...result,
    action: result.action as Decision,
    reasons: result.reasons.filter((reason): reason is string => typeof reason === "string"),
    findings: result.findings.flatMap(toFinding),
  }
}

function storedRedactions(text: string): GuardFinding[] {
  // 稽核結果的命中位置對應偵測當下的文字，從儲存後的標籤重建顯示位置。
  return Array.from(text.matchAll(/<([A-Z][A-Z_0-9]*)>/g), (match) => ({
    entity: match[1],
    start: match.index,
    end: match.index + match[0].length,
  }))
}

function StoredText({ title, text }: { title: string; text: string | null }) {
  return (
    <section className="card events-panel" aria-label={title}>
      <h2 className="section-title">{title}</h2>
      {text
        ? <div className="events-stored-text"><RedactedText text={text} findings={storedRedactions(text)} /></div>
        : <p>沒有儲存內容</p>}
    </section>
  )
}

export default function EventDetail() {
  const { requestId } = useParams()
  const { search } = useLocation()
  const { data, error, isError, isFetching, isPending, refetch } = useRequestDetail(requestId)
  const notFound = !requestId || (isAxiosError(error) && error.response?.status === 404)

  return (
    <section className="events-page">
      <PageHeader kicker="監控" title="事件詳情" actions={
        <Link className="button-secondary" to={{ pathname: "/events", search }}>返回事件調查</Link>
      } />
      {notFound ? (
        <p role="status">找不到這筆請求</p>
      ) : isPending ? (
        <p role="status">正在載入事件詳情…</p>
      ) : isError && (
        <div className="card events-panel">
          <p role="alert">無法載入事件詳情</p>
          <button type="button" onClick={() => void refetch()} disabled={isFetching}>重試</button>
        </div>
      )}
      {data && !notFound && (
        <>
          <section className="card events-panel" aria-label="請求摘要">
            <div className="events-summary-heading">
              <h2 className="section-title">請求摘要</h2>
              <DecisionBadge action={data.decision} />
            </div>
            <dl className="events-summary">
              <div><dt>請求 ID</dt><dd>{data.id}</dd></div>
              <div><dt>時間</dt><dd><time dateTime={data.created_at}>{new Date(data.created_at).toLocaleString("zh-TW")}</time></dd></div>
              <div><dt>使用者 ID</dt><dd>{data.user_id ?? "—"}</dd></div>
              <div><dt>模型</dt><dd>{data.model}</dd></div>
              <div><dt>攔截層</dt><dd>{data.blocked_stage ?? "—"}</dd></div>
              <div><dt>類別</dt><dd>{data.attack_category ?? "—"}</dd></div>
              <div><dt>風險分數</dt><dd>{data.risk_score?.toFixed(2) ?? "—"}</dd></div>
              <div><dt>總延遲</dt><dd>{data.latency_total_ms == null ? "—" : `${data.latency_total_ms} ms`}</dd></div>
            </dl>
          </section>
          <div className="events-contents">
            <StoredText title="遮罩後輸入" text={data.input_redacted} />
            <StoredText title="遮罩後輸出" text={data.output_redacted} />
          </div>
          <GuardGantt results={data.guard_results} />
          {data.guard_results.length > 0 && (
            <section className="events-guards" aria-label="Guard 判定明細">
              <h2 className="section-title">Guard 判定明細</h2>
              {data.guard_results.map((result) => (
                <GuardResultCard key={result.seq} result={toCardResult(result)} />
              ))}
            </section>
          )}
        </>
      )}
    </section>
  )
}
