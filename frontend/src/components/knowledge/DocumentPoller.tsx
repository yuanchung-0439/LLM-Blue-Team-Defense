import { useQueryClient } from "@tanstack/react-query"
import { useEffect } from "react"

import { documentKey, getDocument } from "@/api/knowledge"

export function DocumentPoller({ id, onFinished }: { id: string; onFinished: (id: string) => void }) {
  const client = useQueryClient()

  useEffect(() => {
    const controller = new AbortController()
    let checking = false
    const finish = () => {
      stop()
      onFinished(id)
    }
    const deadline = setTimeout(finish, 60_000)
    const timer = setInterval(async () => {
      if (checking || controller.signal.aborted) return
      checking = true
      try {
        const document = await getDocument(id, controller.signal)
        if (controller.signal.aborted) return
        client.setQueryData(documentKey(id), document)
        if (document.status !== "processing") finish()
      } catch {
        // 暫時無法讀取時，留待下一次輪詢。
      } finally {
        checking = false
      }
    }, 2_000)
    function stop() {
      clearTimeout(deadline)
      clearInterval(timer)
      controller.abort()
    }
    return stop
  }, [client, id, onFinished])

  return null
}
