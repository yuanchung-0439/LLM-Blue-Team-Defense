import type { ReactNode } from "react"

import type { DocumentChunk } from "@/api/knowledge"
import { RedactedText } from "@/components/chat/RedactedText"
import { codePointOffsets } from "@/components/chat/textOffsets"
import { storedRedactions } from "@/components/events/guardResults"

export function ChunkText({ content, spans }: Pick<DocumentChunk, "content" | "spans">) {
  const offsets = codePointOffsets(content)
  const ranges: { start: number; end: number }[] = []
  for (const span of [...spans].sort((left, right) => left.start - right.start)) {
    const start = offsets[span.start]
    const end = offsets[span.end]
    if (start === undefined || end === undefined || end <= start) continue
    const previous = ranges.at(-1)
    if (previous && start <= previous.end) previous.end = Math.max(previous.end, end)
    else ranges.push({ start, end })
  }

  function maskedText(text: string) {
    return <RedactedText text={text} findings={storedRedactions(text)} />
  }
  const parts: ReactNode[] = []
  let cursor = 0
  for (const { start, end } of ranges) {
    if (cursor < start) parts.push(<span key={cursor}>{maskedText(content.slice(cursor, start))}</span>)
    parts.push(<mark className="knowledge-injection" key={start}>{maskedText(content.slice(start, end))}</mark>)
    cursor = end
  }
  return <div className="knowledge-chunk-text">{parts}{maskedText(content.slice(cursor))}</div>
}
