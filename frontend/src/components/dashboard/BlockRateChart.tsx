import { CartesianGrid, Line, LineChart, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"

import type { DashboardInterval, TimeseriesPoint } from "@/api/types"

const dates = new Intl.DateTimeFormat("zh-TW", { month: "numeric", day: "numeric" })
const hours = new Intl.DateTimeFormat("zh-TW", { hour: "2-digit", minute: "2-digit", hourCycle: "h23" })
const dateTimes = new Intl.DateTimeFormat("zh-TW", { dateStyle: "short", timeStyle: "short" })

export function BlockRateChart({ points, interval }: { points?: TimeseriesPoint[]; interval: DashboardInterval }) {
  const data = points?.length ? points.map(({ timestamp, value, total }) => ({
    timestamp,
    rate: total > 0 ? value / total * 100 : 0,
  })) : []

  return (
    <section className="card dashboard-panel" aria-labelledby="dashboard-trend">
      <h2 className="section-title" id="dashboard-trend">攔截率趨勢</h2>
      {data.length ? (
        <div className="dashboard-chart" role="group" aria-label="攔截率折線圖">
          <ResponsiveContainer width="100%" height="100%">
            <LineChart data={data} accessibilityLayer margin={{ top: 12, right: 16, bottom: 0, left: 0 }}>
              <CartesianGrid vertical={false} stroke="var(--bt-chart-grid)" />
              <XAxis
                dataKey="timestamp"
                tickFormatter={(value: string) => (interval === "1d" ? dates : hours).format(new Date(value))}
                tick={{ fill: "var(--bt-muted)", fontSize: 12 }}
                stroke="var(--bt-chart-grid)"
                minTickGap={24}
              />
              <YAxis
                domain={[0, 100]}
                tickFormatter={(value: number) => `${value}%`}
                tick={{ fill: "var(--bt-muted)", fontSize: 12 }}
                stroke="var(--bt-chart-grid)"
                width={46}
              />
              <Tooltip
                labelFormatter={(value: string) => dateTimes.format(new Date(value))}
                formatter={(value: number) => [`${value.toFixed(1)}%`, "攔截率"]}
                wrapperClassName="dashboard-tooltip"
              />
              <Line dataKey="rate" stroke="var(--bt-chart-rose)" strokeWidth={2} dot={data.length === 1} />
            </LineChart>
          </ResponsiveContainer>
        </div>
      ) : <p className="dashboard-muted">{points ? "此範圍沒有請求" : "—"}</p>}
    </section>
  )
}
