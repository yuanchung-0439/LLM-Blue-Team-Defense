import { useEffect } from "react"

import { isDemoMode, usePresentationStore } from "@/stores/presentation"

function typing(target: EventTarget | null): boolean {
  const el = target as HTMLElement | null
  return Boolean(el && (el.tagName === "INPUT" || el.tagName === "TEXTAREA" || el.tagName === "SELECT"
    || el.isContentEditable))
}

/** 全域快捷鍵：Shift+P 簡報模式；劇本載入時 → / ← 下一步 / 上一步（輸入框內不攔截）。 */
export function usePresentationHotkeys() {
  const presentation = usePresentationStore((s) => s.presentation)

  useEffect(() => {
    const root = document.documentElement
    if (presentation && isDemoMode()) root.dataset.presentation = "on"
    else delete root.dataset.presentation
  }, [presentation])

  useEffect(() => {
    if (!isDemoMode()) return
    const onKey = (e: KeyboardEvent) => {
      if (typing(e.target) || e.ctrlKey || e.metaKey || e.altKey) return
      const s = usePresentationStore.getState()
      if (e.shiftKey && (e.key === "P" || e.key === "p")) {
        e.preventDefault()
        s.togglePresentation()
      } else if (s.script && e.key === "ArrowRight") {
        e.preventDefault()
        s.next()
      } else if (s.script && e.key === "ArrowLeft") {
        e.preventDefault()
        s.prev()
      }
    }
    window.addEventListener("keydown", onKey)
    return () => window.removeEventListener("keydown", onKey)
  }, [])
}
