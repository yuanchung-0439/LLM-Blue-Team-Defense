import type { GuardMetric } from "@/api/types"

export function GuardTable({ guards }: { guards?: GuardMetric[] }) {
  return (
    <section className="card dashboard-panel" aria-labelledby="dashboard-guards">
      <h2 className="section-title" id="dashboard-guards">Guard 指標</h2>
      {guards?.length ? (
        <div className="dashboard-table-scroll">
          <table className="dashboard-table" aria-labelledby="dashboard-guards">
            <thead>
              <tr>
                <th scope="col">Guard</th>
                <th scope="col">階段</th>
                <th scope="col">觸發次數</th>
                <th scope="col">平均延遲</th>
              </tr>
            </thead>
            <tbody>
              {guards.map(({ guard, stage, triggered, average_latency_ms }) => (
                <tr key={`${stage}:${guard}`}>
                  <th scope="row">{guard}</th>
                  <td>{stage}</td>
                  <td>{triggered.toLocaleString("zh-TW")}</td>
                  <td>{Math.round(average_latency_ms)} ms</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : <p className="dashboard-muted">{guards ? "此範圍沒有 Guard 指標" : "—"}</p>}
    </section>
  )
}
