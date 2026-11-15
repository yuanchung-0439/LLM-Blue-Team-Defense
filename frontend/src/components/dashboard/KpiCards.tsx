import { Activity, ClipboardList, Clock3, DollarSign, ShieldAlert } from "lucide-react"

import { Link } from "react-router-dom"

import type { ReviewCounts, SummaryResponse } from "@/api/types"

const count = new Intl.NumberFormat("zh-TW")
const currency = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" })

export function KpiCards({ summary, reviewCounts }: { summary?: SummaryResponse; reviewCounts?: ReviewCounts }) {
  const total = summary?.total_requests
  const rate = summary?.block_rate
  const latency = summary?.average_latency_ms
  const cost = summary?.total_cost_usd
  const cards = [
    { label: "總請求", icon: Activity, value: total === undefined ? "—" : count.format(total) },
    { label: "攔截率", icon: ShieldAlert, value: rate === undefined ? "—" : `${(rate * 100).toFixed(1)}%` },
    { label: "平均延遲", icon: Clock3, value: latency === undefined ? "—" : `${count.format(Math.round(latency))} ms` },
    { label: "成本", icon: DollarSign, value: cost === undefined ? "—" : currency.format(cost) },
  ]

  return (
    <div className="dashboard-kpis" aria-label="請求概況">
      {cards.map(({ label, icon: Icon, value }) => (
        <dl className="card dashboard-panel dashboard-kpi" key={label}>
          <dt><span className="dashboard-kpi__icon" aria-hidden="true"><Icon size={19} /></span>{label}</dt>
          <dd>{value}</dd>
        </dl>
      ))}
      <Link to="/review" className="card dashboard-panel dashboard-kpi dashboard-kpi--review">
        <dl>
          <dt><span className="dashboard-kpi__icon" aria-hidden="true"><ClipboardList size={19} /></span>目前待審</dt>
          <dd>{reviewCounts ? count.format(reviewCounts.pending) : "—"}</dd>
        </dl>
        <small>高風險 {reviewCounts ? count.format(reviewCounts.pending_high) : "—"}<br />不受時間範圍影響</small>
      </Link>
    </div>
  )
}
