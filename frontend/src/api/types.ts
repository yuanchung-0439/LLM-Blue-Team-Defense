export type Role = "admin" | "analyst" | "user"
export type Decision = "allow" | "sanitize" | "flag" | "block"
export type DashboardRange = "1h" | "24h" | "7d" | "30d" | "90d"
export type DashboardMetric = "requests" | "blocked" | "latency" | "cost"
export type DashboardInterval = "5m" | "1h" | "1d"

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

export interface GuardResultResponse {
  seq: number
  stage: string
  guard: string
  direction: string
  action: string
  score: number | null
  reasons: unknown[]
  findings: unknown[]
  latency_ms: number
  error: string | null
}

export interface RequestDetail extends RequestSummary {
  input_redacted: string | null
  output_redacted: string | null
  guard_results: GuardResultResponse[]
}

export interface SecurityEventResponse {
  id: string
  request_id: string
  severity: string
  category: string
  summary: string
  status: string
  created_at: string
}

export interface SecurityEventFilters {
  status?: string
  severity?: string
  page?: number
  page_size?: number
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

export interface SummaryResponse {
  total_requests: number
  blocked_requests: number
  block_rate: number
  average_latency_ms: number
  total_cost_usd: number
}

export type DashboardSummary = SummaryResponse

export interface TimeseriesPoint {
  timestamp: string
  value: number
  total: number
}

export interface GuardMetric {
  stage: string
  guard: string
  triggered: number
  blocked: number
  average_latency_ms: number
  p95_latency_ms: number
}

export interface CategoryMetric {
  category: string
  count: number
}

export interface TopUserMetric {
  user_id: string
  username: string
  risk_level: string
  blocked: number
  flagged: number
  total: number
}

export interface SystemInfo {
  version: string
  default_model: string
  judge_model: string
  moderation_model: string
  guard_models_enabled: boolean
  ollama_reachable: boolean
  ollama_models: string[]
}

export interface RedactionSpan {
  entity: string
  start: number
  end: number
}

export type RiskLevel = "low" | "medium" | "high"
export type ReviewStatus = "pending" | "approved" | "edited" | "rejected" | "reused"
export type ReviewMode = "post" | "hold"

export interface UserReview {
  id: string
  status: ReviewStatus
  risk_level: RiskLevel
  final_reply: string | null
  decided_at: string | null
}

export interface ReviewTask extends UserReview {
  request_id: string
  tenant_id: string
  user_id: string | null
  username: string | null
  mode: ReviewMode
  reasons: string[]
  triggered: { guard: string; action: string }[]
  user_message: string
  draft_reply: string | null
  suggested_action: "approve" | "reject"
  reviewer: string | null
  comment: string | null
  reused_from: string | null
  created_at: string
}

export interface ReviewDetail extends ReviewTask {
  guard_results: GuardResultResponse[]
}

export interface ReviewCounts {
  pending: number
  pending_high: number
}

export interface ReviewPage {
  items: ReviewTask[]
  next_cursor: string | null
  counts: ReviewCounts
}

export type ReviewDecision =
  { comment: string | null } & (
    { action: "approve" | "reject"; reply: null } | { action: "edit"; reply: string }
  )

export interface MemorySummary {
  saved: boolean
  memory_id: string | null
  reason: string | null
  recalled: number
}

export interface RetrievalSummary {
  retrieved: number
  removed: number
  docs: { id: string; title: string }[]
}

export type ToolName = "get_appointment" | "list_clinic_schedule" | "send_email"
export type ToolStatus = "executed" | "blocked" | "pending" | "confirmed" | "rejected" | "expired" | "failed"

export interface ToolCallSummary {
  id: string
  name: ToolName | "unknown"
  status: ToolStatus
  reasons: string[]
}

export interface PendingToolCall {
  id: string
  name: ToolName
  arguments: Record<string, string>
  expires_at: string
}

export interface ToolSummary {
  calls: ToolCallSummary[]
  pending: PendingToolCall[]
}

export interface GuardSummary {
  request_id: string
  decision: Decision
  policy_version?: number | null
  triggered: { guard: string; action: Decision; reasons: string[] }[]
  latency_ms: { guards: number; llm: number; total: number }
  redacted_input?: string | null
  redactions: RedactionSpan[] | null
  risk_level?: RiskLevel | null
  pending_review?: boolean | null
  review_task_id?: string | null
  reused_review_id?: string | null
  memory?: MemorySummary | null
  retrieval?: RetrievalSummary | null
  tool?: ToolSummary | null
}

export interface ChatChunk {
  id: string
  object: "chat.completion.chunk"
  created: number
  model: string
  choices: {
    index: number
    delta: {
      role?: "assistant" | null
      content?: string | null
      refusal?: string | null
      tool_calls?: Record<string, unknown>[] | null
    }
    finish_reason?: "stop" | "length" | "tool_calls" | "content_filter" | "function_call" | null
  }[]
  usage?: { prompt_tokens: number; completion_tokens: number; total_tokens: number } | null
  x_guard?: GuardSummary | null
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

export interface ApiKeyInput {
  name: string | null
  rate_limit_rpm: number
  daily_token_budget: number | null
}

export interface ApiKeyCreated extends ApiKeyInput {
  id: string
  key: string
  prefix: string
}

export interface ApiKeySummary extends ApiKeyInput {
  id: string
  prefix: string
  user_id: string | null
  owner_username: string | null
  revoked_at: string | null
  created_at: string
}

export type AuditValue = string | number | boolean | null | AuditValue[] | AuditSnapshot
export interface AuditSnapshot {
  [field: string]: AuditValue
}

export interface AuditLog {
  id: number
  actor_id: string | null
  actor_username: string | null
  action: string
  target_type: string
  target_id: string | null
  before: AuditSnapshot | null
  after: AuditSnapshot | null
  created_at: string
}

export interface AuditLogFilters {
  action?: string
  target_type?: string
  since?: string
}

export interface AuditLogPage {
  items: AuditLog[]
  next_cursor: string | null
}

export interface AuditLogFacets {
  actions: string[]
  target_types: string[]
}
