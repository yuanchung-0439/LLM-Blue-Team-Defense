import { create } from "zustand"

import type { GuardSummary, RedactionSpan, ReviewStatus } from "@/api/types"

export const UNFINISHED_INPUT = "（未完成）"
export const UNSAVED_INPUT = "（未經遮罩，未保存原文）"
export const REVIEW_PENDING = "這則訊息需要人工審查，審查完成後會在這裡顯示回覆。"
const NEW_CONVERSATION = "新對話"

window.localStorage.removeItem("bt-chat-v1")

export interface ChatMessageView {
  id: string
  role: "user" | "assistant"
  text: string
  displayText?: string
  status: "checking" | "streaming" | "pending_review" | "done" | "blocked" | "error"
  reviewStatus?: Exclude<ReviewStatus, "pending">
  requestId?: string
  redactions?: RedactionSpan[]
  guard?: GuardSummary
}

export interface Conversation {
  id: string
  title: string
  sessionId: string
  messages: ChatMessageView[]
}

interface SavedChat {
  conversations: Conversation[]
  activeId: string | null
}

interface ChatState extends SavedChat {
  accountId: string | null
  setAccount: (id: string | null) => void
  newConversation: () => string
  selectConversation: (id: string) => void
  appendMessage: (convId: string, message: ChatMessageView) => void
  updateMessage: (convId: string, msgId: string, patch: Partial<ChatMessageView>) => void
  deleteConversation: (id: string) => void
}

function storageKey(accountId: string) {
  return `bt-chat-v2:${accountId}`
}

function loadChat(accountId: string | null): SavedChat {
  const empty = { conversations: [], activeId: null }
  const saved = accountId && window.localStorage.getItem(storageKey(accountId))
  if (!saved) return empty
  try {
    const data = JSON.parse(saved) as SavedChat | null
    if (Array.isArray(data?.conversations)) return data
  } catch {
    // 儲存資料損毀時，從空白對話開始。
  }
  return empty
}

function updateConversation(
  conversations: Conversation[],
  id: string,
  update: (conversation: Conversation) => Conversation,
) {
  return conversations.map((conversation) => conversation.id === id ? update(conversation) : conversation)
}

function persistMessage(message: ChatMessageView): ChatMessageView {
  if (message.role === "user" && message.status === "checking") {
    return { id: message.id, role: "user", text: UNFINISHED_INPUT, status: "error" }
  }
  if (message.role === "assistant" && message.status === "streaming") {
    return { ...message, text: "", status: "error" }
  }
  if (message.status === "pending_review") {
    return { ...message, text: REVIEW_PENDING, displayText: undefined }
  }
  return { ...message, displayText: undefined }
}

export const useChatStore = create<ChatState>(
  (set, get) => ({
    conversations: [],
    activeId: null,
    accountId: null,
    setAccount: (accountId) => {
      if (accountId !== get().accountId) set({ accountId, ...loadChat(accountId) })
    },
    newConversation: () => {
      const id = crypto.randomUUID()
      set((state) => ({
        conversations: [
          { id, title: NEW_CONVERSATION, sessionId: crypto.randomUUID(), messages: [] },
          ...state.conversations,
        ],
        activeId: id,
      }))
      return id
    },
    selectConversation: (id) => set((state) =>
      state.conversations.some((conversation) => conversation.id === id) ? { activeId: id } : state,
    ),
    appendMessage: (convId, message) => set((state) => ({
      conversations: updateConversation(state.conversations, convId, (conversation) => ({
        ...conversation,
        messages: [...conversation.messages, message],
      })),
    })),
    updateMessage: (convId, msgId, patch) => set((state) => ({
      conversations: updateConversation(state.conversations, convId, (conversation) => {
        const messages = conversation.messages.map((message) =>
          message.id === msgId ? { ...message, ...patch } : message,
        )
        const firstChecked = conversation.title === NEW_CONVERSATION
          ? messages.find((message) => message.role === "user" && message.status === "done" && message.text.trim())
          : undefined
        // 標題使用可保存的訊息文字。
        const title = firstChecked ? Array.from(firstChecked.text.trim()).slice(0, 30).join("") : conversation.title
        return { ...conversation, title, messages }
      }),
    })),
    deleteConversation: (id) => set((state) => {
      const conversations = state.conversations.filter((conversation) => conversation.id !== id)
      const activeId = state.activeId === id ? conversations[0]?.id ?? null : state.activeId
      return { conversations, activeId }
    }),
  }),
)

useChatStore.subscribe(({ accountId, conversations, activeId }, previous) => {
  if (!accountId || accountId !== previous.accountId) return
  if (conversations === previous.conversations && activeId === previous.activeId) return

  const saved: SavedChat = {
    activeId,
    conversations: conversations.map((conversation) => ({
      ...conversation,
      messages: conversation.messages.map(persistMessage),
    })),
  }
  window.localStorage.setItem(storageKey(accountId), JSON.stringify(saved))
})
