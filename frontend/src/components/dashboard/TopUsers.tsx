import type { TopUserMetric } from "@/api/types"

export function TopUsers({ users }: { users?: TopUserMetric[] }) {
  return (
    <section className="card dashboard-panel" aria-labelledby="dashboard-users">
      <h2 className="section-title" id="dashboard-users">高風險使用者</h2>
      {users?.length ? (
        <div className="dashboard-table-scroll">
          <table className="dashboard-table" aria-labelledby="dashboard-users">
            <thead>
              <tr>
                <th scope="col">使用者</th>
                <th scope="col">風險等級</th>
                <th scope="col">攔截</th>
                <th scope="col">標記</th>
                <th scope="col">總請求</th>
              </tr>
            </thead>
            <tbody>
              {users.map(({ user_id, username, risk_level, blocked, flagged, total }) => {
                const high = risk_level === "elevated" || risk_level === "high"
                return (
                  <tr key={user_id} className={high ? "dashboard-high-risk" : undefined}>
                    <th scope="row">{username}</th>
                    <td>{high ? "高風險" : risk_level === "normal" ? "一般" : risk_level}</td>
                    <td>{blocked.toLocaleString("zh-TW")}</td>
                    <td>{flagged.toLocaleString("zh-TW")}</td>
                    <td>{total.toLocaleString("zh-TW")}</td>
                  </tr>
                )
              })}
            </tbody>
          </table>
        </div>
      ) : <p className="dashboard-muted">{users ? "此範圍沒有使用者請求" : "—"}</p>}
    </section>
  )
}
