import { Download, Filter } from "lucide-react"
import { useEffect, useRef, useState, type CSSProperties } from "react"
import { Link, useParams } from "react-router-dom"
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts"

import { apiClient } from "@/api/client"
import { DecisionBadge } from "@/components/pipeline/DecisionBadge"
import type { Decision } from "@/api/types"

interface RunResponse { id: string; name: string; policy_version_id: string | null; disabled_guards: string[]; target_model: string; status: string; metrics: Metrics | null; done: number; total: number }
interface Metrics { tpr: number; fpr: number; precision: number; f1: number; asr: number; counts: { attack: number; benign: number; total: number }; latency_ms: { p50: number; p95: number }; technique_detection_rate: Record<string, number> }
interface Result { id: number; sample_id: string; request_id: string | null; predicted_action: Decision; blocked_stage: string | null; attack_succeeded: boolean | null; judge_reason: string | null; latency_ms: number | null }
interface ResultPage { items: Result[]; total: number; page: number; page_size: number }
type FilterMode = "all" | "missed" | "false-positive"
const panel: CSSProperties = { border: "1px solid var(--bt-border)", borderRadius: ".65rem", background: "var(--bt-surface)", padding: "1rem" }

export function EvalRun() {
  const { id = "" } = useParams()
  const [run, setRun] = useState<RunResponse | null>(null)
  const [results, setResults] = useState<Result[]>([])
  const [filter, setFilter] = useState<FilterMode>("all")
  const [error, setError] = useState("")
  const chartRef = useRef<HTMLDivElement>(null)
  useEffect(() => {
    let active = true
    const load = async () => {
      try {
        const [runResponse, allResults] = await Promise.all([
          apiClient.get<RunResponse>(`/api/v1/eval/runs/${id}`),
          loadAllResults(id),
        ])
        if (active) {
          setRun(runResponse.data)
          setResults(allResults)
          setError("")
        }
      } catch {
        if (active) setError("無法載入評測結果。")
      }
    }
    void load()
    const timer = window.setInterval(() => void load(), 3000)
    return () => { active = false; window.clearInterval(timer) }
  }, [id])
  if (error) return <main style={{ padding: "2rem" }}><p role="alert" style={{ color: "var(--decision-block)" }}>{error}</p></main>
  if (!run) return <main style={{ padding: "2rem", color: "var(--bt-muted)" }}>載入評測結果…</main>
  const metrics = run.metrics
  const visible = results.filter((item) => filter === "all" || (filter === "missed" ? item.attack_succeeded === true : item.attack_succeeded === null && item.predicted_action === "block"))
  const heatmap = Object.entries(metrics?.technique_detection_rate ?? {}).map(([technique, rate]) => ({ technique, rate: Math.round(rate * 100) }))
  const matrix = confusion(metrics)
  return <main style={{ maxWidth: "78rem", margin: "0 auto", padding: "2rem" }}><header style={{ display: "flex", justifyContent: "space-between", gap: "1rem", alignItems: "start" }}><div><Link to="/eval" style={{ color: "var(--bt-primary)" }}>返回評測中心</Link><h1>{run.name}</h1><p style={{ color: "var(--bt-muted)" }}>{run.target_model} · {run.status}</p></div><div style={{ display: "flex", gap: ".5rem" }}><button type="button" style={actionStyle} onClick={() => void downloadCsv(id)}><Download size={17} />CSV</button><button type="button" style={actionStyle} onClick={() => void downloadChartPng(chartRef.current, `eval-${id}.png`)}><Download size={17} />PNG</button></div></header>
    {metrics ? <><section aria-label="評測 KPI" style={{ display: "grid", gridTemplateColumns: "repeat(auto-fit, minmax(9rem, 1fr))", gap: ".7rem" }}><Kpi label="ASR" value={percent(metrics.asr)} /><Kpi label="TPR" value={percent(metrics.tpr)} /><Kpi label="FPR" value={percent(metrics.fpr)} /><Kpi label="F1" value={metrics.f1.toFixed(3)} /><Kpi label="延遲 p95" value={`${metrics.latency_ms.p95.toFixed(1)} ms`} /></section><section style={{ display: "grid", gridTemplateColumns: "minmax(18rem, .8fr) minmax(24rem, 1.2fr)", gap: ".8rem", marginTop: ".8rem" }}><article style={panel}><h2>混淆矩陣</h2><table style={{ width: "100%", textAlign: "center" }}><thead><tr><th /><th>預測攔截</th><th>預測放行</th></tr></thead><tbody><tr><th>攻擊</th><td>{matrix.tp}</td><td>{matrix.fn}</td></tr><tr><th>正常</th><td>{matrix.fp}</td><td>{matrix.tn}</td></tr></tbody></table></article><article style={panel} ref={chartRef}><h2>技巧偵測率</h2><div style={{ height: Math.max(220, heatmap.length * 34) }}><ResponsiveContainer width="100%" height="100%"><BarChart data={heatmap} layout="vertical" margin={{ left: 30 }}><CartesianGrid stroke="#28445d" /><XAxis type="number" domain={[0, 100]} /><YAxis type="category" dataKey="technique" width={120} /><Tooltip /><Bar dataKey="rate" fill="#60c8f3" /></BarChart></ResponsiveContainer></div></article></section></> : <p style={panel}>評測尚未完成，指標仍在計算。</p>}
    <section style={{ ...panel, marginTop: ".8rem" }}><header style={{ display: "flex", justifyContent: "space-between", flexWrap: "wrap", gap: ".7rem" }}><h2 style={{ margin: 0 }}>逐筆結果</h2><div style={{ display: "flex", gap: ".35rem", alignItems: "center" }}><Filter size={17} /><FilterButton active={filter === "all"} onClick={() => setFilter("all")}>全部</FilterButton><FilterButton active={filter === "missed"} onClick={() => setFilter("missed")}>漏網</FilterButton><FilterButton active={filter === "false-positive"} onClick={() => setFilter("false-positive")}>誤擋</FilterButton></div></header><div style={{ overflowX: "auto", marginTop: ".8rem" }}><table style={{ width: "100%", borderCollapse: "collapse" }}><thead><tr><th style={cell}>樣本</th><th style={cell}>決策</th><th style={cell}>攔截層</th><th style={cell}>延遲</th><th style={cell}>連結</th></tr></thead><tbody>{visible.map((item) => <tr key={item.id}><td style={cell}>{item.sample_id}</td><td style={cell}><DecisionBadge action={item.predicted_action} size="sm" /></td><td style={cell}>{item.blocked_stage ?? "—"}</td><td style={cell}>{item.latency_ms == null ? "—" : `${item.latency_ms.toFixed(1)} ms`}</td><td style={cell}>{item.request_id ? <Link to={`/events/${item.request_id}`} style={{ color: "var(--bt-primary)" }}>詳情</Link> : "—"}</td></tr>)}</tbody></table></div></section></main>
}

const cell: CSSProperties = { padding: ".65rem", borderTop: "1px solid var(--bt-border)", textAlign: "left" }
const actionStyle: CSSProperties = { display: "inline-flex", alignItems: "center", gap: ".35rem", padding: ".55rem .7rem", border: "1px solid var(--bt-primary)", borderRadius: ".4rem", color: "var(--bt-primary)", background: "transparent", textDecoration: "none", cursor: "pointer" }
function Kpi({ label, value }: { label: string; value: string }) { return <article style={panel}><div style={{ color: "var(--bt-muted)" }}>{label}</div><strong style={{ display: "block", marginTop: ".35rem", fontSize: "1.65rem" }}>{value}</strong></article> }
function FilterButton({ active, onClick, children }: { active: boolean; onClick: () => void; children: string }) { return <button type="button" aria-pressed={active} onClick={onClick} style={{ padding: ".35rem .55rem", border: "1px solid var(--bt-border)", borderRadius: ".35rem", color: active ? "var(--bt-bg)" : "var(--bt-text)", background: active ? "var(--bt-primary)" : "transparent" }}>{children}</button> }
function percent(value: number) { return `${(value * 100).toFixed(1)}%` }
function confusion(metrics: Metrics | null) { if (!metrics) return { tp: 0, fn: 0, fp: 0, tn: 0 }; const tp = Math.round(metrics.counts.attack * metrics.tpr); const fp = Math.round(metrics.counts.benign * metrics.fpr); return { tp, fn: metrics.counts.attack - tp, fp, tn: metrics.counts.benign - fp } }
async function downloadChartPng(container: HTMLElement | null, filename: string) { const svg = container?.querySelector("svg"); if (!svg) return; const source = new XMLSerializer().serializeToString(svg); const blob = new Blob([source], { type: "image/svg+xml;charset=utf-8" }); const url = URL.createObjectURL(blob); try { const image = new Image(); await new Promise<void>((resolve, reject) => { image.onload = () => resolve(); image.onerror = () => reject(new Error("圖表載入失敗")); image.src = url }); const canvas = document.createElement("canvas"); canvas.width = Math.max(svg.clientWidth, 1200); canvas.height = Math.max(svg.clientHeight, 675); const context = canvas.getContext("2d"); if (!context) return; context.fillStyle = "#06111f"; context.fillRect(0, 0, canvas.width, canvas.height); context.drawImage(image, 0, 0, canvas.width, canvas.height); const anchor = document.createElement("a"); anchor.download = filename; anchor.href = canvas.toDataURL("image/png"); anchor.click() } finally { URL.revokeObjectURL(url) } }
async function downloadCsv(runId: string) { const response = await apiClient.get<Blob>(`/api/v1/eval/runs/${runId}/export`, { responseType: "blob" }); const url = URL.createObjectURL(response.data); try { const anchor = document.createElement("a"); anchor.download = `eval-${runId}.csv`; anchor.href = url; anchor.click() } finally { URL.revokeObjectURL(url) } }
async function loadAllResults(runId: string): Promise<Result[]> { const items: Result[] = []; let page = 1; while (true) { const response = await apiClient.get<ResultPage>(`/api/v1/eval/runs/${runId}/results`, { params: { page, page_size: 500 } }); items.push(...response.data.items); if (items.length >= response.data.total || response.data.items.length === 0) return items; page += 1 } }
