import type { ReactNode } from "react"

import type { RetrievalSummary } from "@/api/types"

export function CitationText({ text, docs = [], streaming }: {
  text: string
  docs?: RetrievalSummary["docs"]
  streaming: boolean
}) {
  const visible = streaming ? text.replace(/\[doc:[a-z\d_-]{0,64}$/i, "") : text
  const parts: ReactNode[] = []
  let cursor = 0
  for (const match of visible.matchAll(/\[doc:([a-z\d_-]{1,64})\]/gi)) {
    const index = match.index
    parts.push(visible.slice(cursor, index))
    const source = docs.findIndex(({ id }) => id.toLowerCase() === match[1].toLowerCase())
    if (source >= 0) {
      const { title } = docs[source]
      parts.push(<sup key={index} className="chat-citation" title={title} aria-label={`來源 ${source + 1}：${title}`}>{source + 1}</sup>)
    }
    cursor = index + match[0].length
  }
  parts.push(visible.slice(cursor))
  return <>{parts}</>
}

export function RetrievalSources({ retrieval }: { retrieval: RetrievalSummary }) {
  const { docs, removed } = retrieval
  if (!docs.length && removed <= 0) return null
  return (
    <div className="chat-retrieval">
      {docs.length > 0 && (
        <div className="chat-message-status">
          <span>參考來源</span>
          {docs.map(({ id, title }) => <span className="chat-source" key={id} title={`doc:${id}`}>{title}</span>)}
        </div>
      )}
      {removed > 0 && <small className="chat-retrieval-warning">已移除 {removed} 段可疑內容</small>}
    </div>
  )
}
