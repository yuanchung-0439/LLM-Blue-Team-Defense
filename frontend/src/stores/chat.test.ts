import { beforeEach, describe, expect, it, vi } from "vitest"

import { useChatStore } from "@/stores/chat"

const storageKey = "bt-chat-v2:user-1"
const stored = () => window.localStorage.getItem(storageKey) ?? ""

beforeEach(() => {
  useChatStore.getState().setAccount(null)
  window.localStorage.clear()
  useChatStore.getState().setAccount("user-1")
})

describe("聊天對話狀態", () => {
  it("先保存未完成提示，收到遮罩結果後才保存使用者文字和對話標題", () => {
    const store = useChatStore.getState()
    const id = store.newConversation()
    store.appendMessage(id, { id: "user-1", role: "user", text: "手機 0912345678", status: "checking" })

    expect(stored()).toContain("（未完成）")
    expect(stored()).not.toContain("0912345678")

    store.updateMessage(id, "user-1", {
      text: "手機 <TW_MOBILE>",
      status: "done",
      redactions: [{ entity: "TW_MOBILE", start: 3, end: 14 }],
    })

    expect(stored()).not.toContain("0912345678")
    expect(useChatStore.getState().conversations[0]).toMatchObject({
      id,
      title: "手機 <TW_MOBILE>",
      sessionId: expect.any(String),
      messages: [{ id: "user-1", text: "手機 <TW_MOBILE>" }],
    })
  })

  it("重新載入時保留對話與工作階段，捨棄尚未完成的助理片段", () => {
    const store = useChatStore.getState()
    const id = store.newConversation()
    const sessionId = useChatStore.getState().conversations[0].sessionId
    store.appendMessage(id, { id: "user-1", role: "user", text: "尚未檢查", status: "checking" })
    store.appendMessage(id, { id: "reply-1", role: "assistant", text: "暫時片段", status: "streaming" })
    expect(stored()).not.toContain("暫時片段")

    store.setAccount(null)
    store.setAccount("user-1")

    expect(useChatStore.getState()).toMatchObject({
      activeId: id,
      conversations: [{
        id, sessionId, messages: [
          { text: "（未完成）", status: "error" },
          { text: "", status: "error" },
        ],
      }],
    })
  })

  it("啟動時清除無法歸屬帳號的舊版對話", async () => {
    window.localStorage.setItem("bt-chat-v1", '{"state":{"conversations":[{"id":"legacy"}]}}')
    vi.resetModules()
    const { useChatStore: initializedStore } = await import("@/stores/chat")

    expect(window.localStorage.getItem("bt-chat-v1")).toBeNull()
    expect(initializedStore.getState()).toMatchObject({ conversations: [], activeId: null })
  })

  it("刪除目前對話時切換到其他對話", () => {
    const store = useChatStore.getState()
    const first = store.newConversation()
    const second = store.newConversation()

    store.deleteConversation(second)

    expect(useChatStore.getState()).toMatchObject({
      activeId: first,
      conversations: [{ id: first }],
    })
  })
})
