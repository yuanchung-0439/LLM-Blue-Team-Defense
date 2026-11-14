import type { GuardResultResponse } from "@/api/types"

import "@/pages/events.css"

export function GuardGantt({ results }: { results: GuardResultResponse[] }) {
  const stages = new Map<string, GuardResultResponse[]>()
  for (const result of [...results].sort((a, b) => a.seq - b.seq)) {
    const stage = stages.get(result.stage)
    if (stage) stage.push(result)
    else stages.set(result.stage, [result])
  }

  let total = 0
  const rows = Array.from(stages.values()).flatMap((stage) => {
    const start = total
    total += Math.max(...stage.map((result) => result.latency_ms))
    return stage.map((result) => ({ start, result }))
  })
  const scale = total || 1
  const formatMs = (ms: number) => `${Number(ms.toFixed(2))} ms`

  return (
    <section className="card events-panel" aria-label="Guard 甘特圖">
      <h2 className="section-title">Guard 甘特圖</h2>
      {rows.length ? (
        <div className="events-scroll">
          <div className="guard-gantt">
            <div className="guard-gantt__axis" aria-label="時間軸">
              {(total > 0 ? [0, 0.25, 0.5, 0.75, 1] : [0]).map((fraction) => (
                <span key={fraction}>{formatMs(total * fraction)}</span>
              ))}
            </div>
            {rows.map(({ start, result }) => {
              const description = `${result.guard}：${formatMs(start)} 起，耗時 ${formatMs(result.latency_ms)}`
              return (
                <div className="guard-gantt__row" key={result.seq}>
                  <span>{result.guard}</span>
                  <div className="guard-gantt__track">
                    <span
                      role="img"
                      aria-label={description}
                      title={`${description} · ${result.action.toUpperCase()}`}
                      className={`guard-gantt__bar guard-gantt__bar--${result.action}`}
                      style={{ left: `${(start / scale) * 100}%`, width: `${(result.latency_ms / scale) * 100}%` }}
                    />
                  </div>
                  <span>{formatMs(result.latency_ms)}</span>
                </div>
              )
            })}
          </div>
        </div>
      ) : <p>沒有 Guard 執行紀錄</p>}
    </section>
  )
}
