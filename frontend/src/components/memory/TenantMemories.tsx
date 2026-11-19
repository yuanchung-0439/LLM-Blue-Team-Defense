import { useState } from "react"

import { useTenantMemories, type MemoryKind } from "@/api/memories"
import { RedactedText } from "@/components/chat/RedactedText"
import { storedRedactions } from "@/components/events/guardResults"
import { DeleteMemoryButton } from "@/components/memory/DeleteMemoryButton"

export function TenantMemories() {
  const [kind, setKind] = useState<MemoryKind | "">("")
  const memories = useTenantMemories(kind || undefined)
  const items = memories.data?.pages.flatMap((page) => page.items) ?? []

  return (
    <section className="card flywheel-panel" aria-label="租戶記憶">
      <label>類型
        <select value={kind} onChange={(event) => setKind(event.target.value as typeof kind)}>
          <option value="">全部</option>
          <option value="user">使用者（user）</option>
          <option value="example">範例（example）</option>
        </select>
      </label>
      {memories.isPending && <p role="status">正在載入記憶…</p>}
      {memories.isError && <p role="alert">無法載入記憶 <button type="button" onClick={() => void memories.refetch()}>重試</button></p>}
      {memories.isSuccess && !items.length && <p>沒有符合條件的記憶</p>}
      {items.length > 0 && (
        <div className="flywheel-table-wrap">
          <table className="flywheel-table">
            <thead><tr><th>類型</th><th>使用者</th><th>內容</th><th>來源</th><th>建立時間</th><th>到期時間</th><th>操作</th></tr></thead>
            <tbody>
              {items.map((memory) => (
                <tr key={memory.id}>
                  <td>{memory.kind}</td>
                  <td>{memory.username ?? memory.user_id ?? "—"}</td>
                  <td><RedactedText text={memory.content} findings={storedRedactions(memory.content)} /></td>
                  <td>{memory.source === "chat" ? "聊天" : "資料飛輪"}</td>
                  <td><time dateTime={memory.created_at}>{new Date(memory.created_at).toLocaleString("zh-TW")}</time></td>
                  <td>{memory.expires_at ? <time dateTime={memory.expires_at}>{new Date(memory.expires_at).toLocaleString("zh-TW")}</time> : "不限"}</td>
                  <td><DeleteMemoryButton id={memory.id} scope="tenant" /></td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      )}
      {memories.hasNextPage && (
        <button type="button" className="button-secondary" disabled={memories.isFetching} onClick={() => void memories.fetchNextPage()}>
          {memories.isFetchingNextPage ? "載入中…" : "載入更多"}
        </button>
      )}
    </section>
  )
}
