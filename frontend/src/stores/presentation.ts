import { create } from "zustand"

/** docs/10 §5 Demo 模式：簡報模式與攻擊劇本播放狀態。 */

export interface ScriptStep {
  id: string
  title: string
  prompt?: string
  template_id?: string
  policy?: "off" | "balanced" | "strict"
  /** 演練台開關：顯示隱形字元 / 顯示正規化結果 */
  toggle?: "showInvisible" | "showNormalized"
  /** 不在演練台執行的步驟（切頁、口頭說明），只顯示提示 */
  page?: string
  note?: string
}

export interface DemoScript {
  id: string
  name: string
  steps: ScriptStep[]
}

interface PresentationState {
  presentation: boolean
  script: DemoScript | null
  stepIndex: number
  /** 每次要求執行某一步就遞增，演練台以它判斷是否要發動（同一步可重播） */
  runToken: number
  togglePresentation: () => void
  setPresentation: (on: boolean) => void
  loadScript: (script: DemoScript | null) => void
  goTo: (index: number, run?: boolean) => void
  next: () => void
  prev: () => void
}

const STORAGE_KEY = "blueteam.presentation"

function readStored(): boolean {
  try {
    return window.localStorage.getItem(STORAGE_KEY) === "on"
  } catch {
    return false
  }
}

function store(on: boolean) {
  try {
    window.localStorage.setItem(STORAGE_KEY, on ? "on" : "off")
  } catch {
    // 私密模式等情況無法寫入，不影響功能
  }
}

export const isDemoMode = () => import.meta.env.VITE_DEMO_MODE === "true"

export const usePresentationStore = create<PresentationState>((set, get) => ({
  presentation: readStored(),
  script: null,
  stepIndex: 0,
  runToken: 0,
  togglePresentation: () => get().setPresentation(!get().presentation),
  setPresentation: (on) => {
    store(on)
    set({ presentation: on })
  },
  loadScript: (script) => set({ script, stepIndex: 0, runToken: 0 }),
  goTo: (index, run = true) => {
    const { script, runToken } = get()
    if (!script) return
    const clamped = Math.max(0, Math.min(index, script.steps.length - 1))
    set({ stepIndex: clamped, runToken: run ? runToken + 1 : runToken })
  },
  next: () => {
    const { script, stepIndex, runToken } = get()
    if (!script) return
    // 第一次按「下一步」執行第 1 步；之後每按一次前進並執行
    if (runToken === 0) return get().goTo(0)
    if (stepIndex < script.steps.length - 1) get().goTo(stepIndex + 1)
  },
  prev: () => {
    const { stepIndex } = get()
    get().goTo(stepIndex - 1, false)
  },
}))
