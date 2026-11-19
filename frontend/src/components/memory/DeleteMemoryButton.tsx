import { useState } from "react"

import { useDeleteMemory } from "@/api/memories"
import { ConfirmDialog } from "@/components/layout/ConfirmDialog"

export function DeleteMemoryButton({ id, scope }: { id: string; scope: "personal" | "tenant" }) {
  const [confirming, setConfirming] = useState(false)
  const deletion = useDeleteMemory(scope)

  return (
    <>
      <button type="button" className="button-secondary" onClick={() => { deletion.reset(); setConfirming(true) }}>
        刪除記憶
      </button>
      {confirming && (
        <ConfirmDialog
          title="刪除記憶"
          description="刪除後將無法在對話中召回這筆記憶。"
          confirmLabel="確認刪除"
          pending={deletion.isPending}
          error={deletion.isError ? "無法刪除記憶，請重試。" : undefined}
          onConfirm={() => deletion.mutate(id, { onSuccess: () => setConfirming(false) })}
          onCancel={() => setConfirming(false)}
        />
      )}
    </>
  )
}
