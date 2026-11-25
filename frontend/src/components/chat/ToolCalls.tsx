import axios from "axios"
import { Mail, Wrench } from "lucide-react"
import { useState } from "react"

import { type ToolDecisionAction, useDecideToolCall } from "@/api/toolCalls"
import type { PendingToolCall, ToolCallSummary, ToolSummary } from "@/api/types"
import { TOOL_LABELS, TOOL_REASONS } from "@/components/chat/toolLabels"

const STATUS_TEXT: Record<string, string> = {
  executed: "已執行",
  blocked: "未執行",
  failed: "執行失敗",
}

function callNote({ status, reasons }: ToolCallSummary) {
  const reason = reasons.find((item) => item !== "tool_confirmation_required")
  const text = STATUS_TEXT[status] ?? ""
  return reason && status !== "executed" ? `${text}：${TOOL_REASONS[reason] ?? reason}` : text
}

export function ToolActivity({ tool }: { tool: ToolSummary }) {
  const pendingIds = new Set(tool.pending.map(({ id }) => id))
  const calls = tool.calls.filter(({ id }) => !pendingIds.has(id))
  if (!calls.length && !tool.pending.length) return null
  return (
    <div className="chat-tools">
      {calls.length > 0 && (
        <div className="chat-message-status">
          <Wrench aria-hidden="true" />
          {calls.map((call) => (
            <span key={call.id} className={`chat-tool chat-tool--${call.status}`}>
              {TOOL_LABELS[call.name] ?? call.name}・{callNote(call)}
            </span>
          ))}
        </div>
      )}
      {tool.pending.map((call) => <ToolApproval key={call.id} call={call} />)}
    </div>
  )
}

type Outcome = { tone: "done" | "muted" | "error"; text: string }

function failure(error: unknown): Outcome {
  const status = axios.isAxiosError(error) ? error.response?.status : undefined
  if (status === 409) return { tone: "muted", text: "這個請求已處理或已過期" }
  if (status === 403) return { tone: "error", text: "已不符合目前的防護策略，未寄出" }
  return { tone: "error", text: "處理失敗，請稍後再試" }
}

export function ToolApproval({ call, now = Date.now }: { call: PendingToolCall; now?: () => number }) {
  const decide = useDecideToolCall()
  const [outcome, setOutcome] = useState<Outcome | null>(null)
  const expired = !outcome && new Date(call.expires_at).getTime() <= now()
  const { to, subject, body } = call.arguments
  const email = call.name === "send_email"

  function submit(action: ToolDecisionAction) {
    decide.mutate({ id: call.id, action }, {
      onSuccess: (data) => setOutcome({ tone: data.status === "confirmed" ? "done" : "muted", text: data.message }),
      onError: (error) => setOutcome(failure(error)),
    })
  }

  return (
    <section className="chat-tool-approval" aria-label={`待確認：${TOOL_LABELS[call.name] ?? call.name}`}>
      <header>
        <Mail aria-hidden="true" />
        <strong>{email ? "確認寄出這封信？" : `確認執行「${TOOL_LABELS[call.name] ?? call.name}」？`}</strong>
      </header>
      {email ? (
        <dl>
          <div><dt>收件者</dt><dd>{to}</dd></div>
          <div><dt>主旨</dt><dd>{subject}</dd></div>
          <div><dt>內容</dt><dd>{body}</dd></div>
        </dl>
      ) : (
        <dl>{Object.entries(call.arguments).map(([key, value]) => (
          <div key={key}><dt>{key}</dt><dd>{value}</dd></div>
        ))}</dl>
      )}
      {outcome ? (
        <p className={`chat-tool-outcome chat-tool-outcome--${outcome.tone}`} role="status">{outcome.text}</p>
      ) : expired ? (
        <p className="chat-tool-outcome chat-tool-outcome--muted" role="status">已超過 15 分鐘，請重新提出</p>
      ) : (
        <div className="chat-tool-actions">
          <button className="button-primary" type="button" onClick={() => submit("confirm")} disabled={decide.isPending}>
            {email ? "確認寄出" : "確認執行"}
          </button>
          <button type="button" className="button-secondary" onClick={() => submit("reject")} disabled={decide.isPending}>取消</button>
          {email && <small>收件地址已遮罩，只會寄到診所內部信箱</small>}
        </div>
      )}
    </section>
  )
}
