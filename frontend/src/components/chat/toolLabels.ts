export const TOOL_LABELS: Record<string, string> = {
  get_appointment: "查詢掛號",
  list_clinic_schedule: "查詢門診表",
  send_email: "寄信",
  unknown: "未知工具",
}

export const TOOL_REASONS: Record<string, string> = {
  tool_not_allowed: "此角色不能使用",
  tool_permission_denied: "只能查詢本人資料",
  tool_args_invalid: "參數格式不正確",
  tool_args_pii: "內容含有不能寄出的個資",
  tool_args_pii_unavailable: "個資檢查無法使用",
  tool_external_domain: "只能寄到診所內部信箱",
  tool_duplicate: "重複的呼叫",
  tool_repeat_limit: "短時間內重複太多次",
  tool_repeat_unavailable: "頻率檢查無法使用",
  tool_guard_error: "防護檢查失敗",
  tool_timeout: "執行逾時",
  tool_execution_error: "執行失敗",
  tool_confirmation_required: "需要確認",
  tool_model_timeout: "工具規劃逾時",
  tool_model_error: "工具規劃失敗",
}
