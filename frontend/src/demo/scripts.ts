import type { DemoScript } from "@/stores/presentation"

/** 載入 `demo/scripts/*.json` 的劇本（docs/10 §5.2）。 */
const modules = import.meta.glob<{ default: Omit<DemoScript, "id"> }>("./scripts/*.json", { eager: true })

export const DEMO_SCRIPTS: DemoScript[] = Object.entries(modules)
  .map(([path, mod]) => ({ id: path.replace(/^.*\/|\.json$/g, ""), ...mod.default }))
  .sort((a, b) => a.name.localeCompare(b.name))
