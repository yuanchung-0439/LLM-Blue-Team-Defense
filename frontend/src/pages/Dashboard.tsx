import { useState } from "react"

import {
  useDashboardByCategory,
  useDashboardByGuard,
  useDashboardSummary,
  useDashboardTimeseries,
  useDashboardTopUsers,
  useReviewCounts,
} from "@/api/hooks"
import { PageHeader } from "@/components/layout/PageHeader"
import { BlockRateChart } from "@/components/dashboard/BlockRateChart"
import { CategoryChart } from "@/components/dashboard/CategoryChart"
import { GuardTable } from "@/components/dashboard/GuardTable"
import { KpiCards } from "@/components/dashboard/KpiCards"
import { LiveEventFeed } from "@/components/dashboard/LiveEventFeed"
import { TopUsers } from "@/components/dashboard/TopUsers"

import "./dashboard.css"

const RANGES = ["1h", "24h", "7d"] as const
// 1 小時以 5 分鐘一格，Demo 現場幾分鐘內的流量才看得出變化。
const INTERVALS = { "1h": "5m", "24h": "1h", "7d": "1d" } as const

export default function Dashboard() {
  const [range, setRange] = useState<(typeof RANGES)[number]>("24h")
  const interval = INTERVALS[range]
  const summary = useDashboardSummary(range)
  const timeseries = useDashboardTimeseries("blocked", interval, range, 30_000)
  const guards = useDashboardByGuard(range)
  const categories = useDashboardByCategory(range)
  const users = useDashboardTopUsers(range, 10)
  const reviews = useReviewCounts()
  const queries = [summary, timeseries, guards, categories, users, reviews]
  const interrupted = queries.some((query) => query.isError || query.isPaused)
  const pending = queries.some((query) => query.isPending)

  return (
    <section className="dashboard" aria-labelledby="dashboard-title">
      <PageHeader id="dashboard-title" kicker="監控" title={<em>監控儀表板</em>} actions={
        <div className="dashboard-ranges" role="group" aria-label="統計時間範圍">
          {RANGES.map((value) => (
            <button key={value} type="button" aria-pressed={range === value} onClick={() => setRange(value)}>
              {value}
            </button>
          ))}
        </div>
      } />
      {interrupted ? <p className="dashboard-status" role="status">統計資料：連線中斷，重試中</p> : null}
      {pending && !interrupted ? <p className="dashboard-muted" role="status">正在載入統計資料…</p> : null}
      <KpiCards summary={summary.data} reviewCounts={reviews.data} />
      <div className="dashboard-layout">
        <div className="dashboard-metrics">
          <BlockRateChart points={timeseries.data} interval={interval} />
          <CategoryChart categories={categories.data} />
          <GuardTable guards={guards.data} />
          <TopUsers users={users.data} />
        </div>
        <LiveEventFeed />
      </div>
    </section>
  )
}
