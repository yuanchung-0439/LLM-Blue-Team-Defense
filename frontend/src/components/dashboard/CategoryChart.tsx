import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"

import type { CategoryMetric } from "@/api/types"

export function CategoryChart({ categories }: { categories?: CategoryMetric[] }) {
  return (
    <section className="card dashboard-panel" aria-labelledby="dashboard-categories">
      <h2 className="section-title" id="dashboard-categories">攻擊類別</h2>
      {categories?.length ? (
        <div className="dashboard-chart dashboard-category-chart" role="group" aria-label="攻擊類別長條圖">
          <ResponsiveContainer width="100%" height={Math.max(180, categories.length * 32 + 30)}>
            <BarChart layout="vertical" data={categories} accessibilityLayer margin={{ right: 16 }}>
              <CartesianGrid horizontal={false} stroke="var(--bt-chart-grid)" />
              <XAxis type="number" allowDecimals={false} tick={{ fill: "var(--bt-muted)", fontSize: 12 }} />
              <YAxis
                type="category"
                dataKey="category"
                width={150}
                interval={0}
                tick={{ fill: "var(--bt-muted)", fontSize: 12 }}
              />
              <Tooltip
                cursor={{ fill: "var(--bt-surface-raised)" }}
                wrapperClassName="dashboard-tooltip"
              />
              <Bar dataKey="count" name="事件數" fill="var(--bt-chart-cyan)" maxBarSize={18} radius={[0, 4, 4, 0]} />
            </BarChart>
          </ResponsiveContainer>
        </div>
      ) : <p className="dashboard-muted">{categories ? "此範圍沒有攻擊事件" : "—"}</p>}
    </section>
  )
}
