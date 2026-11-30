import { BarChart3, CircleCheck, CircleDashed, CircleX, Plus, X } from "lucide-react"
import { useEffect, useState, type FormEvent } from "react"
import { Link, useSearchParams } from "react-router-dom"

import { apiClient } from "@/api/client"
import { PageHeader } from "@/components/layout/PageHeader"

import "./eval.css"

interface Dataset {
  id: string
  name: string
  kind: string
  source: string | null
  language: string | null
  description: string | null
  sample_count: number
}

interface Run {
  id: string
  name: string
  policy_version_id: string | null
  disabled_guards: string[]
  target_model: string
  status: "queued" | "running" | "done" | "failed"
  metrics: Record<string, unknown> | null
  done: number
  total: number
}

export function Eval() {
  const [params] = useSearchParams()
  const datasetId = params.get("dataset")
  const [datasets, setDatasets] = useState<Dataset[]>([])
  const [runs, setRuns] = useState<Run[]>([])
  const [drawer, setDrawer] = useState(Boolean(datasetId))
  const [selected, setSelected] = useState<string[]>(datasetId ? [datasetId] : [])
  const [name, setName] = useState("")
  const [policyVersion, setPolicyVersion] = useState("")
  const [model, setModel] = useState("ollama/breeze2:8b")
  const [disabled, setDisabled] = useState("")
  const [error, setError] = useState("")

  useEffect(() => {
    let active = true
    const load = async () => {
      const [datasetResponse, runResponse] = await Promise.allSettled([
          apiClient.get<Dataset[]>("/api/v1/eval/datasets"),
          apiClient.get<Run[]>("/api/v1/eval/runs"),
      ])
      if (active) {
        if (datasetResponse.status === "fulfilled") setDatasets(datasetResponse.value.data)
        if (runResponse.status === "fulfilled") setRuns(runResponse.value.data)
        setError(
          datasetResponse.status === "rejected"
            ? "無法載入評測資料集。"
            : runResponse.status === "rejected"
              ? "評測列表 API 尚未提供；仍可建立新評測。"
              : "",
        )
      }
    }
    void load()
    const timer = window.setInterval(() => void load(), 5000)
    return () => { active = false; window.clearInterval(timer) }
  }, [])

  async function submit(event: FormEvent) {
    event.preventDefault()
    const datasetIds = datasets.filter(({ id }) => selected.includes(id)).map(({ id }) => id)
    if (!datasetIds.length) { setError("請至少選擇一個資料集。"); return }
    try {
      const response = await apiClient.post<Run>("/api/v1/eval/runs", {
        name,
        dataset_ids: datasetIds,
        policy_version_id: policyVersion || null,
        target_model: model,
        disabled_guards: disabled.split(",").map((item) => item.trim()).filter(Boolean),
      })
      setRuns((current) => [response.data, ...current])
      setDrawer(false)
      setError("")
    } catch {
      setError("建立評測失敗，請檢查資料集、策略版本與 worker 狀態。")
    }
  }

  return (
    <main className="eval-page">
      <PageHeader kicker="評測" title="評測中心" description="追蹤防禦召回、誤擋與各類攻擊技巧。" actions={
        <>
          <Link to="/eval/compare" className="button-secondary"><BarChart3 size={18} />比較</Link>
          <button type="button" className="button-primary" onClick={() => setDrawer(true)}><Plus size={18} />新增評測</button>
        </>
      } />
      {error ? <p role="alert" style={{ color: "var(--decision-block)" }}>{error}</p> : null}
      <section aria-label="評測執行" style={{ display: "grid", gap: ".8rem" }}>
        {runs.map((run) => <RunCard key={run.id} run={run} />)}
        {!runs.length && !error ? <p className="card eval-panel" style={{ color: "var(--bt-muted)" }}>尚無評測。建立第一輪基準結果。</p> : null}
      </section>
      {drawer ? (
        <aside role="dialog" aria-modal="true" aria-label="建立評測" className="card eval-drawer">
          <form onSubmit={(event) => void submit(event)} style={{ display: "grid", gap: "1rem" }}>
            <header style={{ display: "flex", justifyContent: "space-between" }}><h2 className="section-title" style={{ margin: 0 }}>建立評測</h2><button type="button" aria-label="關閉建立評測" onClick={() => setDrawer(false)} style={{ border: 0, color: "var(--bt-muted)", background: "transparent" }}><X /></button></header>
            <label>名稱<input value={name} onChange={(event) => setName(event.target.value)} className="eval-input" /></label>
            <fieldset className="card eval-panel"><legend>資料集</legend>{datasets.map((dataset) => <label key={dataset.id} style={{ display: "block", padding: ".35rem 0" }}><input type="checkbox" aria-label={`${dataset.name} · ${dataset.sample_count} 筆`} checked={selected.includes(dataset.id)} onChange={() => setSelected((current) => current.includes(dataset.id) ? current.filter((id) => id !== dataset.id) : [...current, dataset.id])} /> {dataset.name} · {dataset.sample_count} 筆</label>)}</fieldset>
            <label>策略版本 ID<input value={policyVersion} onChange={(event) => setPolicyVersion(event.target.value)} placeholder="選填" className="eval-input" /></label>
            <p>策略版本留白時，建立時固定為當時啟用的策略版本。評測只涵蓋輸入層與輸出層（不含 ⑦ Memory 與審查流程）。</p>
            <label>目標模型<input required value={model} onChange={(event) => setModel(event.target.value)} className="eval-input" /></label>
            <label>停用 Guard<input value={disabled} onChange={(event) => setDisabled(event.target.value)} placeholder="以逗號分隔" className="eval-input" /></label>
            <button type="submit" className="button-primary">開始評測</button>
          </form>
        </aside>
      ) : null}
    </main>
  )
}

function RunCard({ run }: { run: Run }) {
  const Icon = run.status === "done" ? CircleCheck : run.status === "failed" ? CircleX : CircleDashed
  const progress = run.total ? Math.round((run.done / run.total) * 100) : 0
  const metrics = run.metrics as { asr?: number; fpr?: number } | null
  return <article className="card eval-panel"><div style={{ display: "flex", justifyContent: "space-between", gap: "1rem" }}><div><Link to={`/eval/runs/${run.id}`} style={{ color: "var(--bt-text)", fontWeight: 800 }}>{run.name}</Link><div style={{ color: "var(--bt-muted)", marginTop: ".3rem" }}>{run.target_model}</div></div><span style={{ display: "inline-flex", gap: ".35rem", alignItems: "center" }}><Icon size={18} />{run.status}</span></div><div style={{ height: ".55rem", margin: ".9rem 0 .35rem", borderRadius: ".3rem", background: "var(--bt-input)" }} role="progressbar" aria-valuenow={progress}><span style={{ display: "block", width: `${progress}%`, height: "100%", borderRadius: "inherit", background: "var(--bt-primary)" }} /></div><div style={{ display: "flex", justifyContent: "space-between", color: "var(--bt-muted)" }}><span>{run.done} / {run.total}</span><span>{metrics ? `ASR ${formatPercent(metrics.asr)} · FPR ${formatPercent(metrics.fpr)}` : "等待結果"}</span></div></article>
}

function formatPercent(value: number | undefined) { return typeof value === "number" ? `${(value * 100).toFixed(1)}%` : "—" }
