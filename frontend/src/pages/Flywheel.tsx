import { ArrowRight } from "lucide-react"
import { useState } from "react"

import { useCandidates, useGoldenDatasets, type CandidateStatus } from "@/api/flywheel"
import { useTenantMemories } from "@/api/memories"
import { CandidateReview } from "@/components/flywheel/CandidateReview"
import { GoldenDatasets } from "@/components/flywheel/GoldenDatasets"
import { PageHeader } from "@/components/layout/PageHeader"
import { TenantMemories } from "@/components/memory/TenantMemories"

import "./flywheel.css"

const tabs = [
  { id: "candidates", label: "候選資料" },
  { id: "datasets", label: "黃金資料集" },
  { id: "memories", label: "對話記憶" },
] as const

export default function Flywheel() {
  const [tab, setTab] = useState<typeof tabs[number]["id"]>("candidates")
  const [status, setStatus] = useState<CandidateStatus>("pending")
  const candidates = useCandidates(status)
  const datasets = useGoldenDatasets()
  const memories = useTenantMemories()
  const candidateCounts = candidates.data?.pages[0]?.counts
  const memoryCount = memories.data?.pages.reduce((total, page) => total + page.items.length, 0)
  const steps = [
    { label: "候選資料", count: candidateCounts && Object.values(candidateCounts).reduce((total, count) => total + count, 0), unit: "筆" },
    { label: "黃金資料集", count: datasets.data?.length, unit: "個版本" },
    { label: "訓練檔匯出", count: datasets.data && datasets.data.filter(({ status }) => status === "sealed").length * 2, unit: "份可下載檔案" },
    { label: "對話記憶", count: memoryCount === undefined ? undefined : `${memoryCount}${memories.hasNextPage ? "+" : ""}`, unit: "筆" },
  ]

  return (
    <section className="flywheel-page" aria-labelledby="flywheel-title">
      <PageHeader id="flywheel-title" kicker="評測" title="資料飛輪" />
      <ol className="flywheel-steps" aria-label="資料飛輪流程">
        {steps.map(({ label, count, unit }, index) => (
          <li key={label} className="card">
            <span className="flywheel-step-number" aria-hidden="true">0{index + 1}</span>
            <div><strong>{label}</strong><span className="flywheel-step-count">{count ?? "—"} {unit}</span></div>
            {index < steps.length - 1 && <ArrowRight className="flywheel-arrow" size={16} aria-hidden="true" />}
          </li>
        ))}
      </ol>
      <nav className="flywheel-actions" aria-label="資料飛輪分頁">
        {tabs.map(({ id, label }) => (
          <button
            key={id} type="button" className={tab === id ? "button-primary" : "button-secondary"}
            aria-pressed={tab === id} onClick={() => setTab(id)}
          >{label}</button>
        ))}
      </nav>
      {tab === "candidates" && <CandidateReview status={status} query={candidates} onStatusChange={setStatus} />}
      {tab === "datasets" && <GoldenDatasets query={datasets} />}
      {tab === "memories" && <TenantMemories />}
    </section>
  )
}
