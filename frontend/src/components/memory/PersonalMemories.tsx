import { useId, useState } from "react"
import { ChevronDown } from "lucide-react"

import { usePersonalMemories } from "@/api/memories"
import { RedactedText } from "@/components/chat/RedactedText"
import { storedRedactions } from "@/components/events/guardResults"
import { DeleteMemoryButton } from "@/components/memory/DeleteMemoryButton"

export function PersonalMemories() {
  const [open, setOpen] = useState(false)
  const id = useId()
  const memories = usePersonalMemories(open)

  return (
    <section className="chat-memories">
      <button className="button-secondary" type="button" aria-expanded={open} aria-controls={id} onClick={() => setOpen(!open)}>
        我的記憶 <ChevronDown size={16} aria-hidden="true" />
      </button>
      <div id={id} hidden={!open}>
        {open && (
          <>
            {memories.isPending && <p role="status">正在載入記憶…</p>}
            {memories.isError && <p role="alert">無法載入記憶 <button type="button" onClick={() => void memories.refetch()}>重試</button></p>}
            {memories.data?.length === 0 && <p className="chat-muted">目前沒有個人記憶</p>}
            {Boolean(memories.data?.length) && (
              <ul className="chat-memory-list">
                {memories.data?.map(({ id, content }) => (
                  <li key={id}>
                    <RedactedText text={content} findings={storedRedactions(content)} />
                    <DeleteMemoryButton id={id} scope="personal" />
                  </li>
                ))}
              </ul>
            )}
          </>
        )}
      </div>
    </section>
  )
}
