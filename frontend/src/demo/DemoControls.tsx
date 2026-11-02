import { Clapperboard, ScrollText } from "lucide-react"

import { DEMO_SCRIPTS } from "@/demo/scripts"
import { isDemoMode, usePresentationStore } from "@/stores/presentation"

import "@/demo/presentation.css"

/** 演練台右上的 🎬 簡報模式 / 📜 劇本控制（只在 VITE_DEMO_MODE=true 時出現）。 */
export function DemoControls() {
  const { presentation, togglePresentation, script, loadScript } = usePresentationStore()
  if (!isDemoMode()) return null
  return (
    <div className="demo-controls">
      <button type="button" aria-pressed={presentation} onClick={togglePresentation}
              title="Shift + P">
        <Clapperboard size={16} aria-hidden />簡報模式
      </button>
      <label>
        <ScrollText size={16} aria-hidden />劇本
        <select value={script?.id ?? ""}
                onChange={(e) => loadScript(DEMO_SCRIPTS.find((s) => s.id === e.target.value) ?? null)}>
          <option value="">（不使用）</option>
          {DEMO_SCRIPTS.map((s) => <option key={s.id} value={s.id}>{s.name}</option>)}
        </select>
      </label>
    </div>
  )
}
