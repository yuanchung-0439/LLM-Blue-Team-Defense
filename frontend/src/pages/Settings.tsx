import { useQueryClient } from "@tanstack/react-query"
import { isAxiosError } from "axios"
import { useRef, useState, type FormEvent } from "react"

import { useDemoActions, useLoadDemoSnapshot, useSystemInfo } from "@/api/hooks"
import type { Decision } from "@/api/types"
import { PageHeader } from "@/components/layout/PageHeader"
import { LiveToast, type LiveToastItem } from "@/components/LiveToast"
import { ACTIVE_POLICY_KEY } from "@/components/policy/api"

import "./settings.css"

const decisionLabels: Record<Decision, string> = {
  allow: "放行",
  sanitize: "遮罩",
  flag: "標記",
  block: "阻擋",
}

function errorMessage(error: unknown) {
  if (isAxiosError<{ detail?: unknown }>(error)) {
    const detail = error.response?.data?.detail
    if (typeof detail === "string") return detail
    if (!error.response) return "無法連線或請求逾時，請稍後再試。"
  }
  return error instanceof Error ? error.message : "請稍後再試。"
}

export default function Settings() {
  const systemInfo = useSystemInfo()
  const { reset, warmup, startTraffic, stopTraffic } = useDemoActions()
  const snapshot = useLoadDemoSnapshot()
  const client = useQueryClient()
  const resetDialog = useRef<HTMLDialogElement>(null)
  const toastId = useRef(0)
  const [toasts, setToasts] = useState<LiveToastItem[]>([])
  const [trafficStatus, setTrafficStatus] = useState<"running" | "stopped">()
  const [stepId, setStepId] = useState("")

  const info = systemInfo.data
  const trafficPending = startTraffic.isPending || stopTraffic.isPending
  const trafficLabel = trafficStatus === "running" ? "執行中" : "已停止"

  function notify(title: string, message: string, decision: Decision = "allow") {
    const item = { id: String(++toastId.current), decision, title, message }
    setToasts((current) => [...current.slice(-2), item])
  }

  async function confirmReset() {
    resetDialog.current?.close()
    try {
      const result = await reset.mutateAsync()
      notify("Demo 資料已重置", `目前策略為 ${result.active_policy} v${result.active_policy_version}。`)
      void client.invalidateQueries({ queryKey: ACTIVE_POLICY_KEY })
      void client.invalidateQueries({ queryKey: ["dashboard"] })
      void client.invalidateQueries({ queryKey: ["events"] })
    } catch (error) {
      notify("重置 Demo 資料失敗", errorMessage(error), "block")
    }
  }

  async function warmModel() {
    try {
      const result = await warmup.mutateAsync()
      if (result.llm_called) {
        notify("模型預熱完成", "預熱請求已呼叫模型。")
      } else {
        notify("預熱流程結束", "預熱請求未呼叫模型。", "flag")
      }
    } catch (error) {
      notify("預熱模型失敗", errorMessage(error), "block")
    }
  }

  async function changeTraffic(running: boolean) {
    try {
      if (running) {
        const result = await startTraffic.mutateAsync(undefined)
        setTrafficStatus("running")
        notify(result.status === "already_running" ? "背景流量已在執行" : "背景流量已啟動", "")
      } else {
        await stopTraffic.mutateAsync()
        setTrafficStatus("stopped")
        notify("背景流量已停止", "")
      }
    } catch (error) {
      notify(running ? "啟動背景流量失敗" : "停止背景流量失敗", errorMessage(error), "block")
    }
  }

  async function viewSnapshot(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const id = stepId.trim()
    if (!id || snapshot.isPending) return
    try {
      const result = await snapshot.mutateAsync(id)
      notify("快照已載入", `步驟 ID：${result.step_id}`)
    } catch (error) {
      notify("讀取快照失敗", errorMessage(error), "block")
    }
  }

  return (
    <div className="settings-page">
      <PageHeader kicker="防禦設定" title="系統設定" />

      <section className="card settings-panel" aria-labelledby="settings-system-title">
        <h2 className="section-title" id="settings-system-title">系統資訊</h2>
        {systemInfo.isPending && <p role="status">正在讀取系統資訊…</p>}
        {systemInfo.isError && <p role="alert">系統資訊讀取失敗：{errorMessage(systemInfo.error)}</p>}
        {info && (
          <>
            <dl className="settings-details">
              <div><dt>系統版本</dt><dd>{info.version}</dd></div>
              <div><dt>預設模型</dt><dd>{info.default_model}</dd></div>
              <div><dt>Judge 模型</dt><dd>{info.judge_model}</dd></div>
              <div><dt>內容審查模型</dt><dd>{info.moderation_model}</dd></div>
              <div><dt>Guard 模型</dt><dd>{info.guard_models_enabled ? "已啟用" : "未啟用"}</dd></div>
              <div>
                <dt>Ollama</dt>
                <dd>
                  <span
                    role="status"
                    aria-label="Ollama 連線狀態"
                    className={info.ollama_reachable ? "settings-status--ready" : "settings-status--error"}
                  >
                    {info.ollama_reachable ? "可連線" : "無法連線"}
                  </span>
                </dd>
              </div>
            </dl>
            <h3>Ollama 已下載模型</h3>
            {info.ollama_models.length > 0 ? (
              <ul className="settings-models">
                {info.ollama_models.map((model) => <li key={model}>{model}</li>)}
              </ul>
            ) : (
              <p>{info.ollama_reachable ? "沒有已下載的模型。" : "目前無法取得模型清單。"}</p>
            )}
          </>
        )}
      </section>

      <section className="card settings-panel" aria-labelledby="settings-demo-title">
        <h2 className="section-title" id="settings-demo-title">Demo 工具</h2>
        <div className="settings-tools">
          <section className="card settings-tool">
            <h3>重置資料</h3>
            <button
              type="button"
              className="settings-danger"
              disabled={reset.isPending}
              onClick={() => resetDialog.current?.showModal()}
            >
              重置 Demo 資料
            </button>
            {reset.isPending && <p role="status">正在重置 Demo 資料…</p>}
          </section>

          <section className="card settings-tool">
            <h3>模型預熱</h3>
            <button className="button-primary" type="button" disabled={warmup.isPending} onClick={warmModel}>預熱模型</button>
            {warmup.isPending && (
              <div className="settings-progress" role="status">
                <progress aria-label="模型預熱進度" />
                <span>正在預熱模型…</span>
              </div>
            )}
            {warmup.data && (
              <dl className="settings-details">
                <div><dt>防禦判定</dt><dd>{decisionLabels[warmup.data.decision]}</dd></div>
                <div><dt>防禦檢查</dt><dd>{warmup.data.guards} 項</dd></div>
                <div><dt>模型呼叫</dt><dd>{warmup.data.llm_called ? "已呼叫" : "未呼叫"}</dd></div>
                <div><dt>耗時</dt><dd>{warmup.data.latency_ms} 毫秒</dd></div>
              </dl>
            )}
          </section>

          <section className="card settings-tool">
            <h3>背景流量</h3>
            <p role="status" aria-label="背景流量狀態">
              {trafficPending ? "正在更新狀態…" : trafficStatus ? `最後確認：${trafficLabel}` : "未確認"}
            </p>
            <div className="settings-actions">
              <button type="button" disabled={trafficPending} onClick={() => changeTraffic(true)}>
                啟動背景流量
              </button>
              <button type="button" disabled={trafficPending} onClick={() => changeTraffic(false)}>
                停止背景流量
              </button>
            </div>
          </section>

          <section className="card settings-tool">
            <h3>快照檢視</h3>
            <form onSubmit={viewSnapshot}>
              <label htmlFor="settings-step-id">步驟 ID</label>
              <div className="settings-actions">
                <input
                  id="settings-step-id"
                  maxLength={100}
                  value={stepId}
                  disabled={snapshot.isPending}
                  onChange={(event) => setStepId(event.target.value)}
                />
                <button className="button-primary" type="submit" disabled={!stepId.trim() || snapshot.isPending}>檢視快照</button>
              </div>
            </form>
            {snapshot.isPending && <p role="status">正在讀取快照…</p>}
            {snapshot.data && (
              <div className="settings-snapshot">
                <p>步驟 ID：{snapshot.data.step_id}</p>
                <h4>回應</h4>
                <pre>{snapshot.data.response}</pre>
                <h4>中繼資料</h4>
                <pre>{JSON.stringify(snapshot.data.metadata, null, 2)}</pre>
              </div>
            )}
          </section>
        </div>
      </section>

      <dialog
        ref={resetDialog}
        className="card settings-dialog"
        aria-labelledby="settings-reset-title"
        aria-describedby="settings-reset-description"
      >
        <h2 className="section-title" id="settings-reset-title">確認重置 Demo 資料</h2>
        <p id="settings-reset-description">此操作會清除 Demo 事件與待審資料、重設使用者風險等級，並啟用 balanced 策略。</p>
        <div className="settings-actions">
          <button autoFocus type="button" onClick={() => resetDialog.current?.close()}>取消</button>
          <button type="button" className="settings-danger" onClick={confirmReset}>確認重置</button>
        </div>
      </dialog>

      <LiveToast items={toasts} onDismiss={(id) => setToasts((current) => current.filter((item) => item.id !== id))} />
    </div>
  )
}
