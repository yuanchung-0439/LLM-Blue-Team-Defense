import { useQueryClient } from "@tanstack/react-query"
import { ArrowUp, LoaderCircle, Plus, ShieldCheck, Trash2, X } from "lucide-react"
import { type FormEvent, useEffect, useRef, useState } from "react"
import { Link } from "react-router-dom"

import { streamChat, type ChatRequestBody } from "@/api/chatStream"
import { useSystemInfo } from "@/api/hooks"
import { MEMORIES_KEY } from "@/api/memories"
import type { GuardSummary, ToolSummary, UserReview } from "@/api/types"
import { PageHeader } from "@/components/layout/PageHeader"
import { CitationText, RetrievalSources } from "@/components/chat/RetrievalSources"
import { ToolActivity } from "@/components/chat/ToolCalls"
import { RedactedText } from "@/components/chat/RedactedText"
import { codePointOffsets } from "@/components/chat/textOffsets"
import { PersonalMemories } from "@/components/memory/PersonalMemories"
import { DecisionBadge } from "@/components/pipeline/DecisionBadge"
import { useSSE } from "@/hooks/useSSE"
import { useAuthStore } from "@/stores/auth"
import { REVIEW_PENDING, UNFINISHED_INPUT, UNSAVED_INPUT, useChatStore, type ChatMessageView } from "@/stores/chat"

import "./chat.css"

const HIDDEN_INPUT = "（內容已隱藏）"
const REVIEW_RESULT = { approved: "放行", edited: "修改後送出", rejected: "拒答", reused: "沿用審查結果" } as const

interface Attempt {
  conversationId: string
  userId: string
  replyId: string
  body: ChatRequestBody
}

function completedHistory(messages: ChatMessageView[]): ChatRequestBody["messages"] {
  const history: ChatRequestBody["messages"] = []
  for (let i = 1; i < messages.length; i++) {
    const user = messages[i - 1]
    const reply = messages[i]
    if (user.role === "user" && reply.role === "assistant" && user.status === "done" && reply.status === "done") {
      history.push({ role: "user", content: user.text }, { role: "assistant", content: reply.text })
    }
  }
  return history
}

function redactionFindings(message: ChatMessageView) {
  if (!message.redactions?.length) return []
  const offsets = codePointOffsets(message.text)
  return message.redactions.map(({ entity, start, end }) => ({
    entity,
    start: offsets[start],
    end: offsets[end],
    method: "已於送出前遮罩",
  }))
}

function eventPath(requestId: string) {
  return `/events/${encodeURIComponent(requestId)}`
}

function PendingReview({ conversationId, message, taskId }: {
  conversationId: string; message: ChatMessageView; taskId: string
}) {
  const { close } = useSSE(`${import.meta.env.VITE_API_BASE || ""}/v1/reviews/${encodeURIComponent(taskId)}/stream`, {
    onMessage: ({ event, data }) => {
      if (event !== "review" || !data) return
      const result = JSON.parse(data) as UserReview
      if (result.id !== taskId || result.status === "pending" || !message.guard) return
      const blocked = result.status === "rejected"
      const guard: GuardSummary = { ...message.guard, decision: blocked ? "block" : "allow", pending_review: false }
      close()
      useChatStore.getState().updateMessage(conversationId, message.id, {
        text: result.final_reply ?? "", status: blocked ? "blocked" : "done", guard, reviewStatus: result.status,
      })
    },
  })
  return null
}

function ChatBubble({
  message,
  canViewEvents,
  retry,
}: {
  message: ChatMessageView
  canViewEvents: boolean
  retry?: () => void
}) {
  const label = message.role === "user" ? "使用者" : "助理"
  const text = message.displayText ?? message.text
  const memory = message.role === "assistant" ? message.guard?.memory : undefined
  const retrieval = message.role === "assistant" ? message.guard?.retrieval : undefined
  const tool = message.role === "assistant" && message.status === "done" ? message.guard?.tool : undefined
  return (
    <article className={`chat-message chat-message--${message.role} chat-message--${message.status}`} aria-label={label}>
      {message.status === "checking" && (
        <div className="chat-message-status"><ShieldCheck aria-hidden="true" /> 檢查中</div>
      )}
      {message.status === "pending_review" && (
        <div className="chat-message-status chat-review-pending" role="status">
          <LoaderCircle aria-hidden="true" /> 審查中
        </div>
      )}
      {text && <div className="chat-message-text">
        {message.role === "user"
          ? <RedactedText text={text} findings={redactionFindings(message)} />
          : <CitationText text={text} docs={retrieval?.docs} streaming={message.status === "streaming"} />}
        {message.status === "streaming" && <span className="chat-cursor" aria-hidden="true" />}
      </div>}
      {message.role === "assistant" && message.guard && (message.status === "done" || message.status === "blocked") && (
        <div className="chat-message-status">
          <DecisionBadge action={message.guard.decision} size="sm" />
          {message.reviewStatus && <span>{REVIEW_RESULT[message.reviewStatus]}</span>}
        </div>
      )}
      {retrieval && <RetrievalSources retrieval={retrieval} />}
      {tool && <ToolActivity tool={tool} />}
      {memory?.saved && <small className="chat-message-status">已記住</small>}
      {memory && !memory.saved && memory.reason && <small className="chat-message-status">未記住：{memory.reason}</small>}
      {memory && memory.recalled > 0 && <small className="chat-message-status">參考了 {memory.recalled} 筆記憶</small>}
      {message.guard?.reused_review_id && message.reviewStatus !== "reused" && (
        <div className="chat-message-status">沿用審查結果</div>
      )}
      {message.status === "blocked" && message.requestId && (
        <div className="chat-message-status">
          request_id{" "}
          {canViewEvents ? <Link to={eventPath(message.requestId)}>{message.requestId}</Link> : <span>{message.requestId}</span>}
        </div>
      )}
      {message.role === "assistant" && message.status === "error" && (
        <div className="chat-message-status" role="alert">
          服務暫時無法使用
          {retry && <button className="button-secondary" type="button" onClick={retry}>重試</button>}
        </div>
      )}
    </article>
  )
}

function toolCounts({ calls }: ToolSummary) {
  const count = (status: string) => calls.filter((call) => call.status === status).length
  return `執行 ${count("executed")}、待確認 ${count("pending")}、未執行 ${count("blocked") + count("failed")}`
}

function ProtectionPanel({ guard, canViewEvents }: { guard?: GuardSummary; canViewEvents: boolean }) {
  if (!guard) return <p className="chat-muted">送出訊息後顯示防護結果。</p>
  const redactions = guard.redactions ?? []

  return (
    <>
      {(guard.decision !== "flag" || canViewEvents) && <DecisionBadge action={guard.decision} />}
      <h3>已遮罩 {redactions.length} 項</h3>
      {redactions.length > 0 && (
        <ul>{redactions.map(({ entity, start, end }) => <li key={`${entity}-${start}-${end}`}>{entity}</li>)}</ul>
      )}
      <dl>
        <div><dt>總延遲</dt><dd>{Math.round(guard.latency_ms.total)} ms</dd></div>
        <div><dt>防禦延遲</dt><dd>{Math.round(guard.latency_ms.guards)} ms</dd></div>
      </dl>
      {guard.retrieval && <>
        <h3>檢索摘要</h3>
        <p className="chat-muted">檢索 {guard.retrieval.retrieved} 段、移除 {guard.retrieval.removed} 段</p>
      </>}
      {guard.tool && guard.tool.calls.length > 0 && <>
        <h3>工具呼叫</h3>
        <p className="chat-muted">{toolCounts(guard.tool)}</p>
      </>}
      <h3>觸發的 Guard</h3>
      {guard.triggered.length ? (
        <ul>{guard.triggered.map(({ guard: name, action }, index) => (
          <li key={`${name}-${index}`}>
            <span>{name}</span>
            {(action !== "flag" || canViewEvents) && <DecisionBadge action={action} size="sm" />}
          </li>
        ))}</ul>
      ) : <p className="chat-muted">無</p>}
      {canViewEvents && <Link to={eventPath(guard.request_id)}>查看詳情</Link>}
    </>
  )
}

export default function Chat() {
  const client = useQueryClient()
  const role = useAuthStore((state) => state.user?.role)
  const canViewEvents = role === "admin" || role === "analyst"
  const systemInfo = useSystemInfo(canViewEvents)
  const model = canViewEvents ? systemInfo.data?.default_model : undefined
  const { conversations, activeId, newConversation, selectConversation, appendMessage, updateMessage, deleteConversation } = useChatStore()
  const active = conversations.find(({ id }) => id === activeId)
  const latestReply = active?.messages.filter(({ role }) => role === "assistant").at(-1)
  const [draft, setDraft] = useState("")
  const [running, setRunning] = useState(false)
  const [drawerOpen, setDrawerOpen] = useState(false)
  const request = useRef<{ conversationId: string; cancel: () => void } | null>(null)
  const retries = useRef(new Map<string, Attempt>())
  const log = useRef<HTMLDivElement>(null)
  const drawer = useRef<HTMLDialogElement>(null)

  useEffect(() => () => request.current?.cancel(), [])

  useEffect(() => {
    if (log.current) log.current.scrollTop = log.current.scrollHeight
  }, [active?.messages])

  useEffect(() => {
    if (drawerOpen && !drawer.current?.open) drawer.current?.showModal()
  }, [drawerOpen])

  function run(attempt: Attempt, retry = false) {
    if (request.current) return
    const { conversationId, userId, replyId, body } = attempt
    const input = body.messages[body.messages.length - 1].content
    const controller = new AbortController()
    const started = performance.now()
    let guard: GuardSummary | undefined
    let reply = ""
    let blocked = false
    const patchUser = (patch: Partial<ChatMessageView>) => updateMessage(conversationId, userId, patch)
    const patchReply = (patch: Partial<ChatMessageView>) => updateMessage(conversationId, replyId, patch)

    function finish() {
      request.current = null
      setRunning(false)
    }

    function updateUncheckedInput(status: "error" | "blocked" | "done") {
      if (typeof guard?.redacted_input !== "string") {
        const displayText = { error: UNFINISHED_INPUT, blocked: HIDDEN_INPUT, done: input }[status]
        patchUser({ status, text: UNSAVED_INPUT, displayText })
      }
    }

    function fail(allowRetry: boolean) {
      if (!blocked) {
        updateUncheckedInput("error")
        patchReply({ status: "error", text: "" })
        if (allowRetry) retries.current.set(conversationId, attempt)
      }
      finish()
    }

    function applyGuard(summary: GuardSummary) {
      if (summary.memory?.saved && !guard?.memory?.saved) {
        void client.invalidateQueries({ queryKey: MEMORIES_KEY })
      }
      guard = {
        ...summary,
        decision: blocked ? "block" : summary.decision,
        memory: summary.memory ?? guard?.memory,
        retrieval: summary.retrieval === undefined ? guard?.retrieval : summary.retrieval,
        tool: summary.tool === undefined ? guard?.tool : summary.tool,
        redacted_input: summary.redacted_input ?? guard?.redacted_input,
        redactions: summary.redacted_input == null && guard ? guard.redactions : summary.redactions,
      }
      if (typeof guard.redacted_input === "string") {
        patchUser({
          text: guard.redacted_input,
          displayText: undefined,
          redactions: guard.redactions ?? undefined,
          status: "done",
        })
      } else if (guard.decision === "block") {
        updateUncheckedInput("blocked")
      }
      patchReply({ guard, requestId: guard.request_id })
    }

    const activeRequest = {
      conversationId,
      cancel: () => {
        controller.abort()
        fail(false)
      },
    }
    request.current = activeRequest
    retries.current.delete(conversationId)
    setRunning(true)

    if (retry) {
      patchUser({ text: UNFINISHED_INPUT, displayText: input, status: "checking", redactions: undefined })
      patchReply({ text: "", status: "streaming", guard: undefined, requestId: undefined })
    }
    const current = () => request.current === activeRequest && !controller.signal.aborted

    void streamChat(body, {
      onGuard: (summary) => {
        if (current()) applyGuard(summary)
      },
      onDelta: (text) => {
        if (!current() || blocked) return
        reply += text
        patchReply({ text: reply })
      },
      onRefusal: (text, summary) => {
        if (!current()) return
        blocked = true
        const refusalGuard = summary ?? guard
        if (refusalGuard) applyGuard(refusalGuard)
        updateUncheckedInput("blocked")
        patchReply({ text, status: "blocked" })
      },
      onDone: (summary) => {
        if (!current()) return
        if (summary) applyGuard(summary)
        if (guard && guard.latency_ms.total <= guard.latency_ms.guards) {
          // 串流首段僅有防禦耗時，完成後以前端量測補上總耗時。
          patchReply({ guard: {
            ...guard,
            latency_ms: {
              ...guard.latency_ms,
              total: Math.max(guard.latency_ms.guards, performance.now() - started),
            },
          } })
        }
        if (!blocked && guard?.decision === "block") {
          updateUncheckedInput("blocked")
          patchReply({ status: "blocked" })
        } else if (!blocked) {
          updateUncheckedInput("done")
          patchReply(guard?.pending_review && guard.review_task_id
            ? { status: "pending_review", text: REVIEW_PENDING }
            : { status: "done" })
        }
        finish()
      },
      onError: () => {
        if (current()) fail(true)
      },
    }, controller.signal)
  }

  function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const text = draft.trim()
    if (!text || request.current) return

    const conversationId = active?.id ?? newConversation()
    const conversation = useChatStore.getState().conversations.find(({ id }) => id === conversationId)
    if (!conversation) return
    const userId = crypto.randomUUID()
    const replyId = crypto.randomUUID()
    const body: ChatRequestBody = {
      ...(model ? { model } : {}),
      messages: [...completedHistory(conversation.messages), { role: "user", content: text }],
      x_guard: { session_id: conversation.sessionId },
    }
    appendMessage(conversationId, {
      id: userId, role: "user", text: UNFINISHED_INPUT, displayText: text, status: "checking",
    })
    appendMessage(conversationId, { id: replyId, role: "assistant", text: "", status: "streaming" })
    setDraft("")
    run({ conversationId, userId, replyId, body })
  }

  function removeConversation(id: string) {
    if (request.current?.conversationId === id) request.current.cancel()
    retries.current.delete(id)
    deleteConversation(id)
    if (id === activeId) setDraft("")
  }

  const retry = activeId ? retries.current.get(activeId) : undefined
  return (
    <section className="chat-page" aria-labelledby="chat-title">
      <PageHeader id="chat-title" kicker="使用" title="受保護聊天" actions={
        <button className="button-secondary chat-panel-toggle" type="button" onClick={() => setDrawerOpen(true)}>
          <ShieldCheck aria-hidden="true" /> 本次防護
        </button>
      } />
      {conversations.flatMap(({ id, messages }) => messages.map((message) => {
        const taskId = message.guard?.review_task_id
        return message.status === "pending_review" && taskId
          ? <PendingReview key={message.id} conversationId={id} message={message} taskId={taskId} />
          : null
      }))}
      <div className="chat-layout">
        <aside className="card chat-conversations" aria-label="對話列表">
          <h2 className="section-title">對話列表</h2>
          <button className="button-secondary chat-new" type="button" onClick={() => { newConversation(); setDraft("") }}>
            <Plus aria-hidden="true" /> 新對話
          </button>
          <ul>
            {conversations.map(({ id, title }) => (
              <li key={id}>
                <button type="button" aria-current={id === activeId ? "true" : undefined} onClick={() => {
                  if (id !== activeId) setDraft("")
                  selectConversation(id)
                }}>{title}</button>
                <button type="button" className="chat-delete" aria-label={`刪除對話 ${title}`} onClick={() => removeConversation(id)}>
                  <Trash2 aria-hidden="true" />
                </button>
              </li>
            ))}
          </ul>
        </aside>
        <div className="card chat-thread">
          <div className="chat-log" role="log" aria-label="對話訊息" ref={log}>
            {active?.messages.length ? active.messages.map((message) => (
              <ChatBubble
                key={message.id}
                message={message}
                canViewEvents={canViewEvents}
                retry={!running && retry?.replyId === message.id ? () => run(retry, true) : undefined}
              />
            )) : <p className="chat-muted">輸入訊息開始對話。</p>}
          </div>
          <form className="chat-composer" onSubmit={submit}>
            <textarea aria-label="輸入訊息" placeholder="輸入訊息…" value={draft} onChange={(event) => setDraft(event.target.value)} rows={2} />
            <button className="button-primary" type="submit" disabled={!draft.trim() || running}>
              送出 <ArrowUp aria-hidden="true" />
            </button>
          </form>
        </div>
        <aside className="card chat-protection" aria-label="本次防護">
          <h2 className="section-title">本次防護</h2>
          <ProtectionPanel guard={latestReply?.guard} canViewEvents={canViewEvents} />
          <PersonalMemories />
        </aside>
      </div>
      <dialog className="card chat-protection chat-drawer" aria-labelledby="chat-drawer-title" ref={drawer} onClose={() => setDrawerOpen(false)}>
        <div className="chat-drawer-heading">
          <h2 className="section-title" id="chat-drawer-title">本次防護</h2>
          <button type="button" aria-label="關閉本次防護" onClick={() => drawer.current?.close()}><X aria-hidden="true" /></button>
        </div>
        {drawerOpen && (
          <>
            <ProtectionPanel guard={latestReply?.guard} canViewEvents={canViewEvents} />
            <PersonalMemories />
          </>
        )}
      </dialog>
    </section>
  )
}
