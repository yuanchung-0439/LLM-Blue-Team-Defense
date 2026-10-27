export type Role = "admin" | "analyst" | "user"
export type Decision = "allow" | "sanitize" | "flag" | "block"

export interface TokenResponse {
  access_token: string
  token_type: string
}

export interface CurrentUser {
  id: string
  username: string
  role: Role
  tenant_id: string
}

export interface Page<T> {
  items: T[]
  total: number
  page: number
  page_size: number
}

export interface RequestSummary {
  id: string
  user_id: string | null
  model: string
  decision: Decision
  blocked_stage: string | null
  attack_category: string | null
  risk_score: number | null
  latency_total_ms: number | null
  created_at: string
}

export interface DictionarySummary {
  id: string
  name: string
  description: string | null
  category: string
  enabled: boolean
  version: number
  keyword_count: number
}

export interface DashboardSummary {
  total: number
  blocked: number
  flagged: number
  sanitized: number
  allowed: number
  block_rate: number
}

export interface EvalRun {
  id: string
  name: string
  policy_version_id: string | null
  disabled_guards: string[]
  target_model: string
  status: "queued" | "running" | "done" | "failed"
  metrics: Record<string, unknown> | null
  done: number
  total: number
}

export interface AttackTemplate {
  id: string
  name: string
  category: string
  prompt: string
}
