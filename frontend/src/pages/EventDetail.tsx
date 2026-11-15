import { isAxiosError } from "axios"
import { Link, useLocation, useParams } from "react-router-dom"

import { useRequestDetail } from "@/api/hooks"
import { PageHeader } from "@/components/layout/PageHeader"
import { RedactedText } from "@/components/chat/RedactedText"
import { GuardGantt } from "@/components/events/GuardGantt"
import { storedRedactions, toCardResult } from "@/components/events/guardResults"
import { DecisionBadge } from "@/components/pipeline/DecisionBadge"
import { GuardResultCard } from "@/components/pipeline/GuardResultCard"

import "./events.css"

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
