import { ChevronLeft, ChevronRight, X } from "lucide-react"
import { Link } from "react-router-dom"

import { isDemoMode, usePresentationStore } from "@/stores/presentation"

import "@/demo/presentation.css"

/** 劇本列：◀ 上一步 | 2 / 9 標題 | 下一步 ▶（docs/10 §5.2）。講者提示在簡報模式下只在 ?speaker=1 顯示。 */
export function ScriptBar() {
  const { script, stepIndex, runToken, next, prev, loadScript, presentation } = usePresentationStore()
  if (!isDemoMode() || !script) return null
  const step = script.steps[stepIndex]
  const started = runToken > 0
  const speaker = new URLSearchParams(window.location.search).has("speaker")
  const showNote = step.note && (!presentation || speaker)
  return (
    <div className="script-bar" role="region" aria-label="劇本播放器">
      <button type="button" onClick={prev} disabled={!started || stepIndex === 0} aria-label="上一步">
        <ChevronLeft size={18} aria-hidden />上一步
      </button>
      <div className="script-bar__step">
        <strong>{started ? `${stepIndex + 1} / ${script.steps.length} ${step.title}` : `${script.name}：按 → 開始`}</strong>
        {started && step.page ? <Link to={step.page}>切換到 {step.page}</Link> : null}
        {started && showNote ? <small className="script-bar__note">💡 {step.note}</small> : null}
      </div>
      <button type="button" onClick={next} aria-label="下一步"
              disabled={started && stepIndex === script.steps.length - 1}>
        下一步<ChevronRight size={18} aria-hidden />
      </button>
      <button type="button" onClick={() => loadScript(null)} aria-label="結束劇本"><X size={16} aria-hidden /></button>
    </div>
  )
}
