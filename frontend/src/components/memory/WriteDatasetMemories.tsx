import { useConvertToMemory } from "@/api/memories"

const skipReasons = {
  pii_blocked: "個資命中阻擋規則",
  injection_detected: "偵測到提示詞注入",
} as const

export function WriteDatasetMemories({ id }: { id: string }) {
  const write = useConvertToMemory(id)
  const skipped = write.data?.skipped ?? []
  return (
    <>
      <button type="button" className="button-secondary" disabled={write.isPending} onClick={() => write.mutate()}>
        寫入對話記憶
      </button>
      {write.data && (
        <div role="status">
          <p>已建立 {write.data.created} 筆對話記憶</p>
          <p>略過 {skipped.length} 筆</p>
          {skipped.length > 0 && (
            <ul>
              {Object.entries(skipReasons).map(([reason, description]) => {
                const count = skipped.filter((item) => item.reason === reason).length
                return count > 0 && <li key={reason}>{description}（{count} 筆）</li>
              })}
            </ul>
          )}
        </div>
      )}
      {write.isError && <p role="alert">無法寫入對話記憶，請重試。</p>}
    </>
  )
}
