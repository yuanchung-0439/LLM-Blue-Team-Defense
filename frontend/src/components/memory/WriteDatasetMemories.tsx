import { useConvertToMemory } from "@/api/memories"

export function WriteDatasetMemories({ id }: { id: string }) {
  const write = useConvertToMemory(id)
  return (
    <>
      <button type="button" className="button-secondary" disabled={write.isPending} onClick={() => write.mutate()}>
        寫入對話記憶
      </button>
      {write.data && <p role="status">已建立 {write.data.created} 筆對話記憶</p>}
      {write.isError && <p role="alert">無法寫入對話記憶，請重試。</p>}
    </>
  )
}
