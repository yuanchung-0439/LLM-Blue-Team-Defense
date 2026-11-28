import { Plus } from "lucide-react"
import { useEffect, useRef, useState, type FormEvent } from "react"

import { useApiKeys, useCreateApiKey, useRevokeApiKey } from "@/api/apiKeys"
import type { ApiKeySummary } from "@/api/types"
import { ConfirmDialog } from "@/components/layout/ConfirmDialog"
import { PageHeader } from "@/components/layout/PageHeader"
import { DecisionBadge } from "@/components/pipeline/DecisionBadge"

import "./api-keys.css"
import "./flywheel.css"

function NewKeyDialog({ onClose }: { onClose: () => void }) {
  const dialog = useRef<HTMLDialogElement>(null)
  const [plaintext, setPlaintext] = useState<string | null>(null)
  const [copyMessage, setCopyMessage] = useState("")
  const [status, setStatus] = useState<"idle" | "pending" | "error">("idle")
  const create = useCreateApiKey()
  const pending = status === "pending"

  useEffect(() => {
    const element = dialog.current
    if (!element || element.open) return
    if (element.showModal) element.showModal()
    else element.open = true
  }, [])

  async function submit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    if (pending || plaintext) return
    const fields = new FormData(event.currentTarget)
    const budget = String(fields.get("budget") ?? "")
    setStatus("pending")
    try {
      const key = await create({
        name: String(fields.get("name") ?? "").trim() || null,
        rate_limit_rpm: Number(fields.get("rpm")),
        daily_token_budget: budget === "" ? null : Number(budget),
      })
      setPlaintext(key)
      setStatus("idle")
    } catch {
      setStatus("error")
    }
  }

  async function copy() {
    if (!plaintext) return
    try {
      await navigator.clipboard.writeText(plaintext)
      setCopyMessage("已複製金鑰。")
    } catch {
      setCopyMessage("複製失敗，請手動選取金鑰並複製。")
    }
  }

  return (
    <dialog
      ref={dialog} className="card confirm-dialog api-keys-dialog" aria-label="新增金鑰" aria-modal="true"
      onCancel={(event) => { event.preventDefault(); if (!pending) onClose() }}
    >
      {plaintext ? (
        <>
          <h2 className="section-title">金鑰已建立</h2>
          <p className="api-keys-warning">此金鑰只會顯示這一次，關閉後無法再查看</p>
          <code className="api-keys-plaintext">{plaintext}</code>
          {copyMessage && <p role="status">{copyMessage}</p>}
          <div className="confirm-dialog-actions">
            <button type="button" className="button-primary" onClick={copy}>複製</button>
            <button type="button" className="button-secondary" onClick={onClose}>關閉</button>
          </div>
        </>
      ) : (
        <form onSubmit={submit}>
          <h2 className="section-title">新增金鑰</h2>
          <fieldset className="api-keys-fields" disabled={pending}>
            <label>用途說明<input name="name" maxLength={80} /></label>
            <label>速率限制（次/分）<input name="rpm" type="number" min={1} max={100000} defaultValue={60} required /></label>
            <label>每日 token 預算<input name="budget" type="number" min={0} max={2147483647} placeholder="不限" /></label>
          </fieldset>
          {status === "error" && <p role="alert">建立金鑰失敗，請重試。</p>}
          <div className="confirm-dialog-actions">
            <button type="button" className="button-secondary" disabled={pending} onClick={onClose}>取消</button>
            <button type="submit" className="button-primary" disabled={pending}>
              {pending ? "正在建立…" : "建立金鑰"}
            </button>
          </div>
        </form>
      )}
    </dialog>
  )
}

export default function ApiKeys() {
  const keys = useApiKeys()
  const revoke = useRevokeApiKey()
  const [creating, setCreating] = useState(false)
  const [selected, setSelected] = useState<ApiKeySummary | null>(null)

  function closeRevoke() {
    setSelected(null)
    revoke.reset()
  }

  return (
    <div className="api-keys-page">
      <PageHeader kicker="防禦設定" title="API 金鑰" actions={
        <button type="button" className="button-primary" onClick={() => setCreating(true)}>
          <Plus size={16} aria-hidden="true" />新增金鑰
        </button>
      } />
      <section className="card flywheel-panel" aria-label="金鑰列表">
        {keys.isPending && <p role="status">正在讀取金鑰…</p>}
        {keys.isError && <p role="alert">讀取金鑰失敗。</p>}
        {keys.data?.length === 0 && <p>目前沒有 API 金鑰。</p>}
        {!!keys.data?.length && (
          <div className="flywheel-table-wrap">
            <table className="flywheel-table">
              <thead>
                <tr>{["用途說明", "前綴", "擁有者", "速率限制（次/分）", "每日 token 預算", "建立時間", "狀態", "操作"].map(
                  (label) => <th key={label} scope="col">{label}</th>,
                )}</tr>
              </thead>
              <tbody>
                {keys.data.map((item) => (
                  <tr key={item.id} className={item.revoked_at ? "api-keys-revoked" : undefined}>
                    <td>{item.name ?? "—"}</td>
                    <td><code>{item.prefix}</code></td>
                    <td>{item.owner_username ?? "—"}</td>
                    <td>{item.rate_limit_rpm}</td>
                    <td>{item.daily_token_budget ?? "不限"}</td>
                    <td><time dateTime={item.created_at}>{new Date(item.created_at).toLocaleString("zh-TW")}</time></td>
                    <td><DecisionBadge label={item.revoked_at ? "已撤銷" : "有效"} action={item.revoked_at ? "block" : "allow"} size="sm" /></td>
                    <td>
                      {!item.revoked_at && (
                        <button
                          type="button" className="button-secondary" aria-label={`撤銷 ${item.name ?? item.prefix}`}
                          onClick={() => setSelected(item)}
                        >撤銷</button>
                      )}
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </section>
      <footer className="card flywheel-panel api-keys-usage">
        <h2 className="section-title">呼叫方式</h2>
        <p>呼叫 OpenAI 相容端點 <code>/v1/chat/completions</code> 時，請加入 HTTP 標頭 <code>{"Authorization: Bearer <金鑰>"}</code>。</p>
      </footer>
      {creating && <NewKeyDialog onClose={() => setCreating(false)} />}
      {selected && (
        <ConfirmDialog
          title="撤銷金鑰" description={`撤銷後，金鑰 ${selected.prefix} 將立即失效。`}
          confirmLabel="確認撤銷" pending={revoke.isPending}
          error={revoke.isError ? "撤銷金鑰失敗，請重試。" : undefined}
          onCancel={closeRevoke}
          onConfirm={() => revoke.mutate(selected.id, { onSuccess: closeRevoke })}
        />
      )}
    </div>
  )
}
