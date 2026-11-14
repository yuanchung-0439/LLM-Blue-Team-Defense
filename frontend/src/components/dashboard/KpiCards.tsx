import { Activity, Clock3, DollarSign, ShieldAlert } from "lucide-react"

import type { SummaryResponse } from "@/api/types"

const count = new Intl.NumberFormat("zh-TW")
const currency = new Intl.NumberFormat("en-US", { style: "currency", currency: "USD" })

export function KpiCards({ summary }: { summary?: SummaryResponse }) {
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
    <dl className="dashboard-kpis" aria-label="請求概況">
      {cards.map(({ label, icon: Icon, value }) => (
        <div className="card dashboard-panel dashboard-kpi" key={label}>
          <dt><span className="dashboard-kpi__icon" aria-hidden="true"><Icon size={19} /></span>{label}</dt>
          <dd>{value}</dd>
        </div>
      ))}
    </dl>
  )
}
