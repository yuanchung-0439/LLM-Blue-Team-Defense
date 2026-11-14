import { useState, type FormEvent } from "react"
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"

import { apiClient } from "@/api/client"
import { PageHeader } from "@/components/layout/PageHeader"

import "./eval.css"

interface CompareRow { run_id: string; name: string; model: string; metrics: { asr?: number; fpr?: number; f1?: number } }

export function EvalCompare() {
  const [ids, setIds] = useState("")
  const [rows, setRows] = useState<CompareRow[]>([])
  const [error, setError] = useState("")
  async function submit(event: FormEvent) { event.preventDefault(); const runIds = ids.split(",").map((item) => item.trim()).filter(Boolean); if (!runIds.length) { setError("請輸入至少一個 run ID。"); return } try { const response = await apiClient.get<CompareRow[]>("/api/v1/eval/compare", { params: { run_ids: runIds.join(",") } }); setRows(response.data); setError("") } catch { setError("無法比較指定評測。") } }
  const chart = rows.map((row) => ({ name: row.name, ASR: (row.metrics.asr ?? 0) * 100, FPR: (row.metrics.fpr ?? 0) * 100, F1: (row.metrics.f1 ?? 0) * 100 }))
  return <main className="eval-page">
    <PageHeader kicker="評測" title="評測比較" />
    <form className="card eval-panel eval-form" onSubmit={(event) => void submit(event)}>
      <label>Run IDs<input className="eval-input" aria-label="Run IDs" value={ids} onChange={(event) => setIds(event.target.value)} placeholder="以逗號分隔" /></label>
      <button className="button-primary" type="submit">比較</button>
    </form>
    {error ? <p role="alert" style={{ color: "var(--decision-block)" }}>{error}</p> : null}{rows.length ? <section className="card eval-panel" style={{ height: "28rem" }}><ResponsiveContainer width="100%" height="100%"><BarChart data={chart}><CartesianGrid stroke="var(--bt-chart-grid)" /><XAxis dataKey="name" tick={{ fill: "var(--bt-muted)" }} /><YAxis unit="%" tick={{ fill: "var(--bt-muted)" }} /><Tooltip /><Legend /><Bar dataKey="ASR" fill="var(--bt-chart-rose)" /><Bar dataKey="FPR" fill="var(--bt-chart-amber)" /><Bar dataKey="F1" fill="var(--decision-allow)" /></BarChart></ResponsiveContainer></section> : null}</main>
}
