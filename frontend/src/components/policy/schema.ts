/** 策略管理：由後端 `GET /api/v1/guards` 的 Pydantic JSON Schema 推導表單欄位。 */

import { z } from "zod"

const reviewMode = z.enum(["post", "hold"])
export const reviewThreshold = z.number().min(0).max(1)
export const reviewSchema = z.object({
  enabled: z.boolean().default(true),
  medium_mode: reviewMode.default("post"),
  high_mode: reviewMode.default("hold"),
  high_score: reviewThreshold.default(0.85),
  high_guards: z.array(z.string()).default(["prompt.injection", "prompt.judge", "output.leak", "output.keyword"]),
  low_moderation_categories: z.array(z.string()).default(["S6", "S7"]),
  reuse: z.object({
    enabled: z.boolean().default(true),
    similarity: reviewThreshold.default(0.92),
  }).default({}),
}).passthrough()

export type ReviewPolicy = z.infer<typeof reviewSchema>

export function defaultReviewPolicy(name: string): ReviewPolicy {
  if (name === "off") return reviewSchema.parse({ enabled: false })
  if (name === "strict") return reviewSchema.parse({ medium_mode: "hold", high_score: 0.7 })
  return reviewSchema.parse({})
}

export type JsonValue = null | boolean | number | string | JsonValue[] | { [key: string]: JsonValue }
export type GuardConfig = Record<string, JsonValue>

export interface PolicyConfig {
  version?: number
  fail_fast: boolean
  on_error: "fail_open" | "fail_closed"
  review?: ReviewPolicy
  stages: Record<string, Record<string, GuardConfig>>
}

export interface GuardSchemaItem {
  name: string
  stage: string
  schema: JsonSchema
}

export interface JsonSchema {
  type?: string
  title?: string
  description?: string
  default?: JsonValue
  enum?: string[]
  minimum?: number
  maximum?: number
  exclusiveMinimum?: number
  items?: JsonSchema
  anyOf?: JsonSchema[]
  $ref?: string
  properties?: Record<string, JsonSchema>
  additionalProperties?: boolean | JsonSchema
  $defs?: Record<string, JsonSchema>
}

export type FieldKind = "toggle" | "slider" | "number" | "select" | "list" | "json" | "text"

export interface FieldSpec {
  key: string
  label: string
  kind: FieldKind
  nullable: boolean
  options?: string[]
  min?: number
  max?: number
  step?: number
  integer?: boolean
  default?: JsonValue
}

const FIELD_LABELS: Record<string, string> = {
  enabled: "啟用",
  action: "命中動作",
  timeout: "逾時（秒）",
  threshold: "門檻",
  entities: "偵測實體",
  block_entities: "直接阻擋的實體",
  mask_style: "遮罩樣式",
  dictionaries: "詞庫",
  pg_block: "Prompt Guard 2 直接阻擋門檻",
  pg_flag: "Prompt Guard 2 可疑門檻",
  deberta_flag: "DeBERTa 可疑門檻",
  zh_flag: "自訓練中文分類器可疑門檻",
  deberta_fallback_flag: "中文分類器不可用時的 DeBERTa 門檻",
  use_judge: "可疑時送 LLM-Judge",
  judge_threshold: "Judge 信心門檻",
  requests_per_minute: "每分鐘請求數",
  max_characters: "最大字元數",
  daily_token_budget: "每日 token 預算",
  category_actions: "類別動作對應",
  mode: "模式",
  allowed_tools: "各角色可用工具",
  email_domain_allowlist: "允許的收件網域",
  max_calls: "每回合最多工具呼叫",
  repeat_limit: "10 分鐘內同參數上限",
  max_retries: "最大重試次數",
  require_confirmation: "需使用者確認的工具",
  max_messages: "訊息則數上限",
  injection_threshold: "歷史注入門檻",
  mask_pii: "遮罩歷史個資",
  scan_injection: "檢查歷史注入",
  drop_client_system: "移除呼叫端 system 訊息",
  strip_artifacts: "移除模板殘留",
  strip_unsafe_markup: "移除 script 與外部圖片",
  remove_unlisted_urls: "移除白名單外網址",
  url_allowlist: "允許的網址網域",
}

export const GUARD_LABELS: Record<string, string> = {
  "input.normalize": "正規化（NFKC / 零寬 / 簡繁 / 全半形）",
  "input.size": "大小限制",
  "input.rate_limit": "限流",
  "input.injection_rules": "注入規則快篩",
  "input.history": "多輪歷史檢查",
  "dlp.pii": "PII 偵測與遮罩",
  "dlp.keyword": "機密關鍵字",
  "dlp.secrets": "憑證 / 金鑰掃描",
  "prompt.injection": "注入偵測（PG2 + 分類器 + Judge）",
  "prompt.judge": "LLM-as-Judge",
  "prompt.canary": "Canary 標記",
  "prompt.template": "輸入隔離模板",
  "retrieval.search": "知識庫檢索（信任分數、注入掃描）",
  "tool.policy": "工具防護（白名單、權限、參數、確認）",
  "output.format": "格式清理與網址白名單",
  "output.citation": "來源引用檢查",
  "output.leak": "系統提示洩漏",
  "output.moderation": "內容安全（Llama Guard）",
  "output.keyword": "輸出關鍵字",
  "output.pii": "輸出個資遮罩",
  "memory.write": "記憶寫入",
  "memory.recall": "記憶召回",
  "runtime.metrics": "用量與 token 預算",
  "runtime.risk": "使用者風險升級",
}

export const STAGE_ORDER = ["input", "dlp", "prompt", "retrieval", "tool", "output", "memory", "runtime"]

function resolve(schema: JsonSchema, root: JsonSchema): JsonSchema {
  if (schema.$ref) {
    const name = schema.$ref.split("/").pop() ?? ""
    return root.$defs?.[name] ?? {}
  }
  return schema
}

/** 由單一 property schema 推導欄位型態。 */
export function fieldSpec(key: string, raw: JsonSchema, root: JsonSchema): FieldSpec {
  let schema = resolve(raw, root)
  let nullable = false
  if (schema.anyOf) {
    const parts = schema.anyOf.map((s) => resolve(s, root))
    nullable = parts.some((s) => s.type === "null")
    schema = { ...parts.find((s) => s.type !== "null"), default: raw.default }
  }
  const base = { key, label: FIELD_LABELS[key] ?? raw.title ?? key, nullable, default: raw.default }
  if (schema.enum) return { ...base, kind: "select", options: schema.enum }
  if (schema.type === "boolean") return { ...base, kind: "toggle" }
  if (schema.type === "number" || schema.type === "integer") {
    const integer = schema.type === "integer"
    const min = schema.minimum ?? schema.exclusiveMinimum
    const max = schema.maximum
    if (!integer && min !== undefined && max !== undefined && max <= 1) {
      return { ...base, kind: "slider", min, max, step: 0.01 }
    }
    return { ...base, kind: "number", min, max, integer, step: integer ? 1 : 0.1 }
  }
  if (schema.type === "array") return { ...base, kind: "list" }
  if (schema.type === "object") return { ...base, kind: "json" }
  return { ...base, kind: "text" }
}

/** `enabled` 由區塊開關控制，不重複出現在欄位清單。 */
export function guardFields(item: GuardSchemaItem): FieldSpec[] {
  const props = item.schema.properties ?? {}
  return Object.entries(props)
    .filter(([key]) => key !== "enabled")
    .map(([key, s]) => fieldSpec(key, s, item.schema))
}

export function guardConfig(config: PolicyConfig, name: string): GuardConfig | undefined {
  const [stage, short] = name.split(".", 2)
  return config.stages[stage]?.[short]
}

/** 不可變更新單一 Guard 設定；未列出的 Guard 視為停用，開啟時建立設定。 */
export function setGuardValue(
  config: PolicyConfig, name: string, key: string, value: JsonValue | undefined,
): PolicyConfig {
  const [stage, short] = name.split(".", 2)
  const current = { ...(config.stages[stage]?.[short] ?? { enabled: false }) }
  if (value === undefined) delete current[key]
  else current[key] = value
  return {
    ...config,
    stages: { ...config.stages, [stage]: { ...config.stages[stage], [short]: current } },
  }
}

export interface DiffItem {
  path: string
  before: JsonValue | undefined
  after: JsonValue | undefined
}

function isObject(v: unknown): v is Record<string, JsonValue> {
  return typeof v === "object" && v !== null && !Array.isArray(v)
}

/** 以路徑列出兩份設定的差異（`version` 欄位不計）。 */
export function diffConfigs(before: unknown, after: unknown, prefix = ""): DiffItem[] {
  if (isObject(before) && isObject(after)) {
    const keys = [...new Set([...Object.keys(before), ...Object.keys(after)])].sort()
    return keys
      .filter((k) => !(prefix === "" && k === "version"))
      .flatMap((k) => diffConfigs(before[k], after[k], prefix ? `${prefix}.${k}` : k))
  }
  if (JSON.stringify(before) === JSON.stringify(after)) return []
  return [{ path: prefix, before: before as JsonValue, after: after as JsonValue }]
}

/** JSON.parse 錯誤轉成「第 N 行」訊息（進階編輯）。 */
export function parseJsonWithLine(text: string): { value?: unknown; error?: string } {
  try {
    return { value: JSON.parse(text) }
  } catch (e) {
    const message = e instanceof Error ? e.message : String(e)
    const pos = /position (\d+)/.exec(message)
    const lineMatch = /line (\d+)/.exec(message)
    const line = lineMatch
      ? Number(lineMatch[1])
      : pos
        ? text.slice(0, Number(pos[1])).split("\n").length
        : null
    return { error: line ? `第 ${line} 行：${message}` : message }
  }
}
