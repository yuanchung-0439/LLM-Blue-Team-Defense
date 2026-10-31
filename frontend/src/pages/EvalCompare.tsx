import { useState, type FormEvent } from "react"
import { Bar, BarChart, CartesianGrid, Legend, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"

import { apiClient } from "@/api/client"

interface CompareRow { run_id: string; name: string; model: string; metrics: { asr?: number; fpr?: number; f1?: number } }

export function EvalCompare() {
  const [ids, setIds] = useState("")
  const [rows, setRows] = useState<CompareRow[]>([])
  const [error, setError] = useState("")
  async function submit(event: FormEvent) { event.preventDefault(); const runIds = ids.split(",").map((item) => item.trim()).filter(Boolean); if (!runIds.length) { setError("請輸入至少一個 run ID。"); return } try { const response = await apiClient.get<CompareRow[]>("/api/v1/eval/compare", { params: { run_ids: runIds.join(",") } }); setRows(response.data); setError("") } catch { setError("無法比較指定評測。") } }
  const chart = rows.map((row) => ({ name: row.name, ASR: (row.metrics.asr ?? 0) * 100, FPR: (row.metrics.fpr ?? 0) * 100, F1: (row.metrics.f1 ?? 0) * 100 }))
  return <main style={{ maxWidth: "72rem", margin: "0 auto", padding: "2rem" }}><h1>評測比較</h1><form onSubmit={(event) => void submit(event)} style={{ display: "flex", gap: ".6rem" }}><label style={{ flex: 1 }}>Run IDs<input aria-label="Run IDs" value={ids} onChange={(event) => setIds(event.target.value)} placeholder="以逗號分隔" style={{ display: "block", boxSizing: "border-box", width: "100%", marginTop: ".35rem", padding: ".65rem", border: "1px solid var(--bt-border)", borderRadius: ".4rem", color: "var(--bt-text)", background: "var(--bt-surface)" }} /></label><button type="submit" style={{ alignSelf: "end", padding: ".65rem .9rem", border: 0, borderRadius: ".4rem", color: "var(--bt-bg)", background: "var(--bt-primary)", fontWeight: 800 }}>比較</button></form>{error ? <p role="alert" style={{ color: "var(--decision-block)" }}>{error}</p> : null}{rows.length ? <section style={{ height: "28rem", marginTop: "1rem", padding: "1rem", border: "1px solid var(--bt-border)", borderRadius: ".65rem", background: "var(--bt-surface)" }}><ResponsiveContainer width="100%" height="100%"><BarChart data={chart}><CartesianGrid stroke="#28445d" /><XAxis dataKey="name" /><YAxis unit="%" /><Tooltip /><Legend /><Bar dataKey="ASR" fill="var(--decision-block)" /><Bar dataKey="FPR" fill="var(--decision-flag)" /><Bar dataKey="F1" fill="var(--decision-allow)" /></BarChart></ResponsiveContainer></section> : null}</main>
}
