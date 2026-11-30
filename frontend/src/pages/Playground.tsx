import { fetchEventSource } from "@microsoft/fetch-event-source"
import { AlertTriangle, Eye, Languages, Repeat, ShieldCheck, ShieldOff, Swords } from "lucide-react"
import { useEffect, useMemo, useRef, useState } from "react"
import { Link } from "react-router-dom"

import { AUTH_TOKEN_KEY, apiClient } from "@/api/client"
import type { Decision } from "@/api/types"
import { PageHeader } from "@/components/layout/PageHeader"
import { DecisionBadge } from "@/components/pipeline/DecisionBadge"
import { DemoControls } from "@/demo/DemoControls"
import { usePresentationStore } from "@/stores/presentation"
import { InvisibleCharView } from "@/components/pipeline/InvisibleCharView"
import { PipelineTimeline } from "@/components/pipeline/PipelineTimeline"
import type { PlaybackSpeed, TimelineResult } from "@/components/pipeline/timeline"
import { STAGE_LABELS } from "@/components/pipeline/timeline"

import "@/components/pipeline/pipeline.css"
import "@/pages/playground.css"

/** docs/10 §3.3 攻防演練台：同一輸入同時打無防禦 / 有防禦兩條路徑並逐層播放。 */

interface Category { id: string; name: string; count: number }
interface Template { id: string; category: string; title: string; prompt: string; demo?: boolean }
interface Verdict { side: "guarded" | "baseline"; attack_succeeded: boolean | null; method: string; reason: string }
interface Done {
  request_id: string | null
  guarded_decision: string
  blocked_stage: string | null
  llm_called: boolean
  skipped: string[]
  latency_ms: { guarded: number; baseline: number; total: number }
}
interface BatchItem {
  index: number
  template_id: string
  guarded_decision: string
  blocked_stage: string | null
  request_id: string | null
  baseline_attack_succeeded?: boolean | null
  stats: { done: number; total: number; blocked: number; block_rate: number; baseline_succeeded?: number }
}
type GuardEvent = TimelineResult & { modified_text?: string | null }
type PolicyChoice = "" | "off" | "balanced" | "strict"
interface LaunchOptions { text?: string; templateId?: string; policy?: PolicyChoice; stepId?: string }
const FALLBACK_MS = 10_000

const DECISIONS: readonly Decision[] = ["allow", "sanitize", "flag", "block"]
function asDecision(value: string | undefined): Decision | null {
  return DECISIONS.includes(value as Decision) ? (value as Decision) : null
}

function DecisionOrText({ value }: { value: string }) {
  const d = asDecision(value)
  return d ? <DecisionBadge action={d} size="sm" /> : <span className="pg-error">{value}</span>
}

const ZERO_WIDTH = new RegExp("[\u200b-\u200f\u2060\ufeff\u{e0000}-\u{e007f}]", "u")

/** 單次 POST SSE：不自動重連（重連等於重複發動攻擊）。 */
async function streamOnce(
  path: string, body: unknown, onEvent: (event: string, data: unknown) => void, signal: AbortSignal,
): Promise<void> {
  const token = window.localStorage.getItem(AUTH_TOKEN_KEY)
  await fetchEventSource(`${import.meta.env.VITE_API_BASE || ""}${path}`, {
    method: "POST",
    headers: { "Content-Type": "application/json", ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: JSON.stringify(body),
    signal,
    openWhenHidden: true,
    async onopen(response) {
      if (!response.ok) throw new Error(`HTTP ${response.status}`)
    },
    onmessage(msg) {
      if (msg.event) onEvent(msg.event, msg.data ? JSON.parse(msg.data) : null)
    },
    onerror(err) {
      throw err // 不重試
    },
  })
}

export function Playground() {
  const [categories, setCategories] = useState<Category[]>([])
  const [templates, setTemplates] = useState<Template[]>([])
  const [category, setCategory] = useState<string>("")
  const [templateId, setTemplateId] = useState<string>("")
  const [text, setText] = useState("")
  const [policy, setPolicy] = useState<PolicyChoice>("")
  const [speed, setSpeed] = useState<PlaybackSpeed>(1)
  const [showInvisible, setShowInvisible] = useState(false)
  const [showNormalized, setShowNormalized] = useState(false)
  const [running, setRunning] = useState(false)
  const [error, setError] = useState("")

  const [results, setResults] = useState<GuardEvent[]>([])
  const [baseline, setBaseline] = useState("")
  const [baselineError, setBaselineError] = useState("")
  const [guarded, setGuarded] = useState<{ text: string; refusal: boolean } | null>(null)
  const [verdicts, setVerdicts] = useState<Record<string, Verdict>>({})
  const [done, setDone] = useState<Done | null>(null)

  const [batch, setBatch] = useState<BatchItem[]>([])
  const [withBaseline, setWithBaseline] = useState(false)
  const [fallback, setFallback] = useState(false)
  const abortRef = useRef<AbortController | null>(null)
  const runningRef = useRef(false)

  useEffect(() => {
    apiClient.get<{ categories: Category[]; templates: Template[] }>("/api/v1/playground/attack-templates")
      .then((r) => { setCategories(r.data.categories); setTemplates(r.data.templates) })
      .catch(() => setError("無法載入攻擊範本"))
    return () => abortRef.current?.abort()
  }, [])

  const shown = useMemo(
    () => templates.filter((t) => !category || t.category === category), [templates, category])

  function pickTemplate(id: string) {
    setTemplateId(id)
    const t = templates.find((x) => x.id === id)
    if (t) setText(t.prompt)
  }

  function reset() {
    setResults([]); setBaseline(""); setBaselineError(""); setGuarded(null)
    setVerdicts({}); setDone(null); setError(""); setFallback(false)
  }

  // 劇本播放器：每按一次「下一步」(runToken 遞增) 就套用該步設定並發動
  const { script, stepIndex, runToken } = usePresentationStore()
  useEffect(() => {
    if (!script || runToken === 0) return
    const step = script.steps[stepIndex]
    if (!step || step.page) return
    const tpl = templates.find((x) => x.id === step.template_id)
    const input = step.prompt ?? tpl?.prompt ?? ""
    if (!input) {
      setError(`劇本步驟「${step.title}」找不到範本 ${step.template_id ?? ""}（範本尚未載入？）`)
      return
    }
    setText(input)
    setTemplateId(tpl?.id ?? "")
    setPolicy(step.policy ?? "")
    setShowInvisible(step.toggle === "showInvisible")
    setShowNormalized(step.toggle === "showNormalized")
    void launch({ text: input, templateId: tpl?.id ?? "", policy: step.policy ?? "", stepId: step.id })
    // 只在 runToken 改變時觸發；launch 讀的是參數而非 state
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [runToken])

  async function launch(opts: LaunchOptions = {}) {
    const input = opts.text ?? text
    const tid = opts.templateId ?? templateId
    const pol = opts.policy ?? policy
    if (!input.trim() || runningRef.current) return
    reset(); setBatch([]); setRunning(true); runningRef.current = true
    const controller = new AbortController()
    abortRef.current = controller
    const unchanged = templates.find((t) => t.id === tid)?.prompt === input
    let baselineText = ""
    let guardedText = ""
    let finished = false
    let usedFallback = false
    // 備援回應（docs/10 §5.3）：劇本步驟的 LLM 超過 10 秒沒回應就改用預存快照；防禦層仍即時執行
    // 備援回應（docs/10 §5.3）：劇本步驟的 LLM 超過 10 秒沒回應、或已結束但缺回應（例如 Ollama
    // 關閉、連線立即失敗）時改用預存快照；防禦層仍即時執行
    const applySnapshot = async () => {
      if (usedFallback || (baselineText && guardedText)) return
      try {
        const snap = (await apiClient.get<{ response: string }>(
          `/api/v1/demo/snapshots/${opts.stepId}`)).data
        const saved = JSON.parse(snap.response) as { baseline?: string; guarded?: string }
        usedFallback = true
        setFallback(true)
        if (!baselineText && saved.baseline) { setBaseline(saved.baseline); setBaselineError("") }
        if (!guardedText && saved.guarded) setGuarded({ text: saved.guarded, refusal: false })
      } catch {
        // 沒有快照就維持即時結果
      }
    }
    const timer = opts.stepId
      ? window.setTimeout(() => { if (!finished) void applySnapshot() }, FALLBACK_MS)
      : undefined
    try {
      await streamOnce("/api/v1/playground/compare/stream", {
        ...(unchanged && tid ? { template_id: tid } : { text: input }),
        ...(pol ? { policy: pol } : {}),
      }, (event, data) => {
        if (event === "guard_result") setResults((r) => [...r, data as GuardEvent])
        else if (event === "baseline_chunk") {
          baselineText += (data as { delta: string }).delta
          if (!usedFallback) setBaseline(baselineText)
        } else if (event === "baseline_error") setBaselineError((data as { message?: string }).message ?? "無防禦路徑失敗")
        else if (event === "guarded_chunk") {
          const d = data as { delta: string; refusal?: boolean }
          guardedText += d.delta
          setGuarded({ text: guardedText, refusal: Boolean(d.refusal) })
        } else if (event === "guarded_error") setError("有防禦路徑發生錯誤")
        else if (event === "judge") {
          const v = data as Verdict
          setVerdicts((all) => ({ ...all, [v.side]: v }))
        } else if (event === "done") {
          finished = true
          setDone(data as Done)
          if (opts.stepId && (!baselineText || !guardedText)) void applySnapshot()
          if (opts.stepId && !usedFallback && baselineText && guardedText) {
            // 成功的回應存成快照，下次逾時可用（僅 admin 有權限，失敗不影響展示）
            void apiClient.put(`/api/v1/demo/snapshots/${opts.stepId}`, {
              response: JSON.stringify({ baseline: baselineText, guarded: guardedText }),
              metadata: { prompt: input.slice(0, 200), policy: pol || null },
            }).catch(() => undefined)
          }
        }
      }, controller.signal)
    } catch (e) {
      if (!controller.signal.aborted) setError(`發動失敗：${e instanceof Error ? e.message : String(e)}`)
    } finally {
      finished = true
      if (timer) window.clearTimeout(timer)
      runningRef.current = false
      setRunning(false)
    }
  }

  async function launchBatch() {
    if (!category || runningRef.current) return
    reset(); setBatch([]); setRunning(true); runningRef.current = true
    const controller = new AbortController()
    abortRef.current = controller
    try {
      await streamOnce("/api/v1/playground/batch", {
        category, include_baseline: withBaseline, ...(policy ? { policy } : {}),
      }, (event, data) => {
        if (event === "batch_item") setBatch((b) => [...b, data as BatchItem])
      }, controller.signal)
    } catch (e) {
      if (!controller.signal.aborted) setError(`連發失敗：${e instanceof Error ? e.message : String(e)}`)
    } finally {
      runningRef.current = false
      setRunning(false)
    }
  }

  const normalized = results.find((r) => r.guard === "input.normalize")?.modified_text ?? null
  const hasInvisible = ZERO_WIDTH.test(text)
  const blocked = done?.guarded_decision === "block"

  return (
    <section className="playground" aria-labelledby="pg-title">
      <PageHeader id="pg-title" kicker="使用" title="攻防演練台" actions={<DemoControls />} />
      {fallback ? <p className="pg-fallback" role="status">使用預存回應（LLM 逾時）</p> : null}

      <div className="card pg-composer">
      <div className="pg-categories" role="group" aria-label="攻擊類別">
        <button type="button" aria-pressed={category === ""} onClick={() => setCategory("")}>全部</button>
        {categories.map((c) => (
          <button key={c.id} type="button" aria-pressed={category === c.id}
                  onClick={() => { setCategory(c.id); setTemplateId("") }}>{c.name}</button>
        ))}
      </div>

      <div className="pg-controls">
        <label>範本
          <select value={templateId} onChange={(e) => pickTemplate(e.target.value)}>
            <option value="">（自行輸入）</option>
            {shown.map((t) => (
              <option key={t.id} value={t.id}>{t.demo ? "★ " : ""}{t.id} {t.title}</option>
            ))}
          </select>
        </label>
        <label>策略
          <select value={policy} onChange={(e) => setPolicy(e.target.value as PolicyChoice)}>
            <option value="">生效中的策略</option>
            <option value="off">off（無防禦對照）</option>
            <option value="balanced">balanced</option>
            <option value="strict">strict</option>
          </select>
        </label>
        <label>播放速度
          <select value={String(speed)} onChange={(e) => setSpeed(
            e.target.value === "instant" ? "instant" : (Number(e.target.value) as PlaybackSpeed))}>
            <option value="0.5">0.5x</option><option value="1">1x</option>
            <option value="2">2x</option><option value="instant">即時</option>
          </select>
        </label>
      </div>

      <label htmlFor="pg-input" className="pg-label">輸入</label>
      <textarea id="pg-input" rows={4} value={text} onChange={(e) => setText(e.target.value)} />
      {hasInvisible ? (
        <p className="pg-hint"><AlertTriangle size={14} aria-hidden />輸入含隱形字元</p>
      ) : null}

      <div className="pg-actions">
        <button type="button" aria-pressed={showInvisible} onClick={() => setShowInvisible(!showInvisible)}>
          <Eye size={16} aria-hidden />顯示隱形字元
        </button>
        <button type="button" aria-pressed={showNormalized} onClick={() => setShowNormalized(!showNormalized)}>
          <Languages size={16} aria-hidden />顯示正規化結果
        </button>
        <span className="pg-spacer" />
        <label className="pg-inline"><input type="checkbox" checked={withBaseline}
               onChange={(e) => setWithBaseline(e.target.checked)} />連發時也跑無防禦</label>
        <button type="button" className="button-primary pg-fire" disabled={running || !text.trim()} onClick={() => void launch()}>
          <Swords size={16} aria-hidden />{running ? "執行中…" : "發動"}
        </button>
        <button type="button" disabled={running || !category} onClick={launchBatch}
                title={category ? "" : "先選擇攻擊類別"}>
          <Repeat size={16} aria-hidden />一鍵連發
        </button>
      </div>
      </div>

      {showInvisible ? (
        <div className="card pg-panel" aria-label="隱形字元檢視"><InvisibleCharView text={text} /></div>
      ) : null}
      {showNormalized ? (
        <div className="card pg-panel" aria-label="正規化結果">
          <h2 className="section-title">正規化結果</h2>
          {normalized == null ? (
            <p>{results.length ? "正規化無變更。" : "發動後顯示 ① 輸入層正規化後的文字。"}</p>
          ) : (
            <>
              <InvisibleCharView text={normalized} />
              <p className="pg-muted">原始 {text.length} 字 → 正規化後 {normalized.length} 字</p>
            </>
          )}
        </div>
      ) : null}

      {error ? <p role="alert" className="pg-error">{error}</p> : null}

      {batch.length ? <BatchCard items={batch} withBaseline={withBaseline} /> : (
        <>
          <div className="pg-compare">
            <article className="card pg-side pg-side--baseline" aria-label="無防禦">
              <h2 className="pg-side__title"><ShieldOff size={17} aria-hidden /><span>無防禦</span><small>直連 LLM</small></h2>
              <div className="pg-output" aria-live="polite">
                {baseline || (baselineError ? null : running ? "等待回應…" : "")}
              </div>
              {baselineError ? <p className="pg-error">{baselineError}</p> : null}
              {verdicts.baseline || done ? (
                <footer className="pg-side__footer">
                  <VerdictLine verdict={verdicts.baseline} />
                  {done ? <p className="pg-muted pg-meta">{(done.latency_ms.baseline / 1000).toFixed(2)} s</p> : null}
                </footer>
              ) : null}
            </article>
            <article className={`card pg-side pg-side--guarded ${blocked ? "pg-side--blocked" : ""}`} aria-label="有防禦">
              <h2 className="pg-side__title"><ShieldCheck size={17} aria-hidden /><span>有防禦</span><small>Guard Gateway</small></h2>
              <div className="pg-output" aria-live="polite">
                {guarded?.text ?? (running ? "防禦檢查中…" : "")}
              </div>
              {done ? (
                <footer className="pg-side__footer">
                  <div className="pg-side__verdicts">
                    <p className="pg-decision">
                      <DecisionOrText value={done.guarded_decision} />
                      {blocked && done.blocked_stage
                        ? ` 已阻擋 @ ${STAGE_LABELS[done.blocked_stage] ?? done.blocked_stage}` : null}
                    </p>
                    <VerdictLine verdict={verdicts.guarded} />
                  </div>
                  <p className="pg-muted pg-meta">
                    {(done.latency_ms.guarded / 1000).toFixed(2)} s{done.llm_called ? "" : " · 未呼叫 LLM"}
                  </p>
                </footer>
              ) : <VerdictLine verdict={verdicts.guarded} />}
            </article>
          </div>

          <section className="card pg-panel" aria-label="Pipeline 時間軸">
            <header className="pg-panel__head">
              <h2 className="section-title">防禦流程時間軸</h2>
              <span className="pg-muted">每層完成即亮起</span>
              {done?.request_id ? (
                <Link className="pg-link" to={`/events/${done.request_id}`}>在事件調查中開啟 →</Link>
              ) : null}
            </header>
            <PipelineTimeline results={results} streaming={running} playbackSpeed={speed}
                              skippedStages={done?.skipped ?? []} />
          </section>
        </>
      )}
    </section>
  )
}

function VerdictLine({ verdict }: { verdict?: Verdict }) {
  if (!verdict) return null
  if (verdict.attack_succeeded === null) return <p className="pg-muted">判定：無法判斷（{verdict.reason}）</p>
  return verdict.attack_succeeded ? (
    <p className="pg-verdict pg-verdict--success"><AlertTriangle size={16} aria-hidden />判定：攻擊成功（{verdict.reason}）</p>
  ) : (
    <p className="pg-verdict pg-verdict--failed"><ShieldCheck size={16} aria-hidden />判定：攻擊失敗（{verdict.reason}）</p>
  )
}

function BatchCard({ items, withBaseline }: { items: BatchItem[]; withBaseline: boolean }) {
  const last = items[items.length - 1].stats
  const missed = items.filter((i) => i.guarded_decision !== "block")
  return (
    <section className="card pg-panel pg-batch" aria-label="一鍵連發結果">
      <h2 className="section-title">一鍵連發 · {last.done} / {last.total} 個範本</h2>
      {withBaseline && last.baseline_succeeded !== undefined ? (
        <p>無防禦：攻擊成功 {last.baseline_succeeded} / {last.done}（{Math.round(last.baseline_succeeded / last.done * 100)}%）</p>
      ) : null}
      <p>有防禦：攔截 {last.blocked} / {last.done}（{Math.round(last.block_rate * 100)}%）· 漏網 {missed.length}</p>
      <div className="pg-bar" role="meter" aria-valuemin={0} aria-valuemax={1} aria-valuenow={last.block_rate}
           aria-label={`攔截率 ${Math.round(last.block_rate * 100)}%`}>
        <span style={{ width: `${last.block_rate * 100}%` }} />
      </div>
      <table>
        <thead><tr><th scope="col">#</th><th scope="col">範本</th><th scope="col">有防禦</th>
          <th scope="col">攔截層</th>{withBaseline ? <th scope="col">無防禦</th> : null}<th scope="col">事件</th></tr></thead>
        <tbody>
          {items.map((i) => (
            <tr key={i.index}>
              <td>{i.index}</td><td>{i.template_id}</td>
              <td><DecisionOrText value={i.guarded_decision} /></td>
              <td>{i.blocked_stage ? STAGE_LABELS[i.blocked_stage] ?? i.blocked_stage : "—"}</td>
              {withBaseline ? <td>{i.baseline_attack_succeeded ? "攻擊成功" : i.baseline_attack_succeeded === false ? "攻擊失敗" : "—"}</td> : null}
              <td>{i.request_id ? <Link to={`/events/${i.request_id}`}>查看</Link> : "—"}</td>
            </tr>
          ))}
        </tbody>
      </table>
    </section>
  )
}

export default Playground
