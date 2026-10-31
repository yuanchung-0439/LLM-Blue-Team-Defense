import { BarChart3, CircleCheck, CircleDashed, CircleX, Plus, X } from "lucide-react"
import { useEffect, useState, type CSSProperties, type FormEvent } from "react"
import { Link } from "react-router-dom"

import { apiClient } from "@/api/client"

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

const panel: CSSProperties = {
  border: "1px solid var(--bt-border)", borderRadius: ".65rem",
  background: "var(--bt-surface)", padding: "1rem",
}
const button: CSSProperties = {
  display: "inline-flex", alignItems: "center", gap: ".45rem", padding: ".65rem .85rem",
  border: "1px solid var(--bt-primary)", borderRadius: ".45rem", color: "var(--bt-bg)",
  background: "var(--bt-primary)", fontWeight: 800, cursor: "pointer",
}

export function Eval() {
  const [datasets, setDatasets] = useState<Dataset[]>([])
  const [runs, setRuns] = useState<Run[]>([])
  const [drawer, setDrawer] = useState(false)
  const [selected, setSelected] = useState<string[]>([])
  const [name, setName] = useState("")
  const [policyVersion, setPolicyVersion] = useState("")
  const [model, setModel] = useState("ollama/llama3.1:8b")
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
    if (!selected.length) { setError("請至少選擇一個資料集。"); return }
    try {
      const response = await apiClient.post<Run>("/api/v1/eval/runs", {
        name,
        dataset_ids: selected,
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
    <main style={{ maxWidth: "76rem", margin: "0 auto", padding: "2rem" }}>
      <header style={{ display: "flex", justifyContent: "space-between", gap: "1rem", alignItems: "start" }}>
        <div><h1 style={{ margin: 0 }}>評測中心</h1><p style={{ color: "var(--bt-muted)" }}>追蹤防禦召回、誤擋與各類攻擊技巧。</p></div>
        <div style={{ display: "flex", gap: ".6rem" }}>
          <Link to="/eval/compare" style={{ ...button, color: "var(--bt-primary)", background: "transparent", textDecoration: "none" }}><BarChart3 size={18} />比較</Link>
          <button type="button" style={button} onClick={() => setDrawer(true)}><Plus size={18} />新增評測</button>
        </div>
      </header>
      {error ? <p role="alert" style={{ color: "var(--decision-block)" }}>{error}</p> : null}
      <section aria-label="評測執行" style={{ display: "grid", gap: ".8rem" }}>
        {runs.map((run) => <RunCard key={run.id} run={run} />)}
        {!runs.length && !error ? <p style={{ ...panel, color: "var(--bt-muted)" }}>尚無評測。建立第一輪基準結果。</p> : null}
      </section>
      {drawer ? (
        <aside role="dialog" aria-modal="true" aria-label="建立評測" style={{ position: "fixed", inset: "0 0 0 auto", zIndex: 40, width: "min(32rem, 100vw)", overflowY: "auto", padding: "1.25rem", borderLeft: "1px solid var(--bt-border)", background: "var(--bt-surface-raised)", boxShadow: "-1rem 0 2rem rgb(0 0 0 / 35%)" }}>
          <form onSubmit={(event) => void submit(event)} style={{ display: "grid", gap: "1rem" }}>
            <header style={{ display: "flex", justifyContent: "space-between" }}><h2 style={{ margin: 0 }}>建立評測</h2><button type="button" aria-label="關閉建立評測" onClick={() => setDrawer(false)} style={{ border: 0, color: "var(--bt-muted)", background: "transparent" }}><X /></button></header>
            <label>名稱<input value={name} onChange={(event) => setName(event.target.value)} style={inputStyle} /></label>
            <fieldset style={panel}><legend>資料集</legend>{datasets.map((dataset) => <label key={dataset.id} style={{ display: "block", padding: ".35rem 0" }}><input type="checkbox" aria-label={`${dataset.name} · ${dataset.sample_count} 筆`} checked={selected.includes(dataset.id)} onChange={() => setSelected((current) => current.includes(dataset.id) ? current.filter((id) => id !== dataset.id) : [...current, dataset.id])} /> {dataset.name} · {dataset.sample_count} 筆</label>)}</fieldset>
            <label>策略版本 ID<input value={policyVersion} onChange={(event) => setPolicyVersion(event.target.value)} placeholder="空白使用目前啟用版本" style={inputStyle} /></label>
            <label>目標模型<input required value={model} onChange={(event) => setModel(event.target.value)} style={inputStyle} /></label>
            <label>停用 Guard<input value={disabled} onChange={(event) => setDisabled(event.target.value)} placeholder="以逗號分隔" style={inputStyle} /></label>
            <button type="submit" style={button}>開始評測</button>
          </form>
        </aside>
      ) : null}
    </main>
  )
}

const inputStyle: CSSProperties = { display: "block", boxSizing: "border-box", width: "100%", marginTop: ".4rem", padding: ".65rem", border: "1px solid var(--bt-border)", borderRadius: ".4rem", color: "var(--bt-text)", background: "var(--bt-bg)" }

function RunCard({ run }: { run: Run }) {
  const Icon = run.status === "done" ? CircleCheck : run.status === "failed" ? CircleX : CircleDashed
  const progress = run.total ? Math.round((run.done / run.total) * 100) : 0
  const metrics = run.metrics as { asr?: number; fpr?: number } | null
  return <article style={panel}><div style={{ display: "flex", justifyContent: "space-between", gap: "1rem" }}><div><Link to={`/eval/runs/${run.id}`} style={{ color: "var(--bt-text)", fontWeight: 800 }}>{run.name}</Link><div style={{ color: "var(--bt-muted)", marginTop: ".3rem" }}>{run.target_model}</div></div><span style={{ display: "inline-flex", gap: ".35rem", alignItems: "center" }}><Icon size={18} />{run.status}</span></div><div style={{ height: ".55rem", margin: ".9rem 0 .35rem", borderRadius: ".3rem", background: "#173149" }} role="progressbar" aria-valuenow={progress}><span style={{ display: "block", width: `${progress}%`, height: "100%", borderRadius: "inherit", background: "var(--bt-primary)" }} /></div><div style={{ display: "flex", justifyContent: "space-between", color: "var(--bt-muted)" }}><span>{run.done} / {run.total}</span><span>{metrics ? `ASR ${formatPercent(metrics.asr)} · FPR ${formatPercent(metrics.fpr)}` : "等待結果"}</span></div></article>
}

function formatPercent(value: number | undefined) { return typeof value === "number" ? `${(value * 100).toFixed(1)}%` : "—" }
