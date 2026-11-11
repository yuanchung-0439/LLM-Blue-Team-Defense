import { create } from "zustand"
import { persist } from "zustand/middleware"

import type { GuardSummary, RedactionSpan } from "@/api/types"

export const UNFINISHED_INPUT = "（未完成）"
const NEW_CONVERSATION = "新對話"

export interface ChatMessageView {
  id: string
  role: "user" | "assistant"
  text: string
  status: "checking" | "streaming" | "done" | "blocked" | "error"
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

interface ChatState {
  conversations: Conversation[]
  activeId: string | null
  newConversation: () => string
  selectConversation: (id: string) => void
  appendMessage: (convId: string, message: ChatMessageView) => void
  updateMessage: (convId: string, msgId: string, patch: Partial<ChatMessageView>) => void
  deleteConversation: (id: string) => void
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
  return message
}

export const useChatStore = create<ChatState>()(persist(
  (set) => ({
    conversations: [],
    activeId: null,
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
        // 標題只取已由伺服器確認的文字。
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
  {
    name: "bt-chat-v1",
    partialize: ({ conversations, activeId }) => ({
      activeId,
      conversations: conversations.map((conversation) => ({
        ...conversation,
        messages: conversation.messages.map(persistMessage),
      })),
    }),
  },
))
