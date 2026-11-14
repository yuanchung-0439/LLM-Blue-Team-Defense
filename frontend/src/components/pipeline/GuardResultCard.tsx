import type { Decision } from "@/api/types"
import { DecisionBadge } from "@/components/pipeline/DecisionBadge"

import "@/components/pipeline/pipeline.css"

export interface GuardFinding {
  entity?: string
  type?: string
  term?: string
  start?: number
  end?: number
  score?: number
  [key: string]: unknown
}

export interface GuardResultView {
  guard: string
  stage: string
  action: Decision
  score: number | null
  latency_ms: number
  reasons: string[]
  findings: GuardFinding[]
}

interface GuardResultCardProps {
  result: GuardResultView
  threshold?: number | null
}

function bounded(value: number) {
  return Math.max(0, Math.min(1, value))
}

function findingName(finding: GuardFinding) {
  return finding.entity ?? finding.type ?? "finding"
}

export function GuardResultCard({ result, threshold }: GuardResultCardProps) {
  const score = result.score == null ? null : bounded(result.score)
  const marker = threshold == null ? null : bounded(threshold)
  return (
    <article className="card guard-result-card">
      <header className="guard-result-card__header">
        <div>
          <h3>{result.guard}</h3>
          <p>
            {result.stage} 層 · {result.latency_ms.toFixed(1)} ms
          </p>
        </div>
        <DecisionBadge action={result.action} />
      </header>

      {score != null && (
        <section className="score-panel" aria-label="風險分數">
          <div className="score-panel__labels">
            <span>分數 {score.toFixed(2)}</span>
            {marker != null && <span>門檻 {marker.toFixed(2)}</span>}
          </div>
          <div
            className="score-track"
            role="meter"
            aria-valuemin={0}
            aria-valuemax={1}
            aria-valuenow={score}
            aria-label={`風險分數 ${score.toFixed(2)}`}
          >
            <span className="score-track__fill" style={{ width: `${score * 100}%` }} />
            {marker != null && (
              <span
                className="score-track__threshold"
                style={{ left: `${marker * 100}%` }}
                aria-label={`門檻 ${marker.toFixed(2)}`}
              />
            )}
          </div>
        </section>
      )}

      {result.reasons.length > 0 && (
        <section className="guard-result-card__section">
          <h4>判定原因</h4>
          <ul>
            {result.reasons.map((reason) => (
              <li key={reason}>{reason}</li>
            ))}
          </ul>
        </section>
      )}

      {result.findings.length > 0 && (
        <div className="finding-table-wrap">
          <table className="finding-table">
            <caption>偵測結果</caption>
            <thead>
              <tr>
                <th scope="col">類型</th>
                <th scope="col">位置</th>
                <th scope="col">內容</th>
              </tr>
            </thead>
            <tbody>
              {result.findings.map((finding, index) => (
                <tr key={`${findingName(finding)}-${finding.start ?? index}`}>
                  <td>{findingName(finding)}</td>
                  <td>
                    {finding.start ?? "—"}–{finding.end ?? "—"}
                  </td>
                  <td>{finding.term ?? (finding.score == null ? "已遮罩" : finding.score.toFixed(2))}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
    </article>
  )
}
