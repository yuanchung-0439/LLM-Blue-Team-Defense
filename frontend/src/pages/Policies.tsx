import { AlertTriangle, CheckCircle2, GitCompare, Save, Undo2 } from "lucide-react"
import { useEffect, useMemo, useState } from "react"

import {
  useActivePolicy,
  useGuardSchemas,
  usePolicies,
  usePolicyVersions,
  useSaveAndActivate,
} from "@/components/policy/api"
import { PageHeader } from "@/components/layout/PageHeader"
import { FieldInput } from "@/components/policy/FieldInput"
import { ReviewFields } from "@/components/policy/ReviewFields"
import {
  GUARD_LABELS,
  STAGE_ORDER,
  defaultReviewPolicy,
  diffConfigs,
  guardConfig,
  guardFields,
  parseJsonWithLine,
  reviewSchema,
  setGuardValue,
  type DiffItem,
  type GuardSchemaItem,
  type PolicyConfig,
} from "@/components/policy/schema"
import { STAGE_LABELS } from "@/components/pipeline/timeline"
import { useAuthStore } from "@/stores/auth"

import "@/components/policy/policy.css"

type Tab = "form" | "json"

/** docs/10 §3.7 策略管理：表單由 `/api/v1/guards` 的 JSON Schema 動態產生。 */
export function Policies() {
  const canEdit = useAuthStore((s) => s.user?.role === "admin")
  const active = useActivePolicy()
  const policies = usePolicies()
  const schemas = useGuardSchemas()
  const [policyId, setPolicyId] = useState<string>()
  const versions = usePolicyVersions(policyId)
  const [versionId, setVersionId] = useState<string>()
  const [draft, setDraft] = useState<PolicyConfig>()
  const [tab, setTab] = useState<Tab>("form")
  const [compareId, setCompareId] = useState<string>("")
  const [confirming, setConfirming] = useState(false)
  const [notice, setNotice] = useState("")
  const save = useSaveAndActivate(policyId)

  // 預設選取目前啟用的策略與版本
  useEffect(() => {
    if (policyId || !policies.data?.length) return
    setPolicyId(active.data?.policy_id ?? policies.data[0].id)
  }, [policies.data, active.data, policyId])

  const selected = versions.data?.find((v) => v.id === versionId)
  // 尚未選定版本時（初次載入 / 切換策略）選最新版本；儲存後 versionId 已指向新版本，不會被舊資料覆蓋
  useEffect(() => {
    const latest = versions.data?.[0]
    if (!versionId && latest) {
      setVersionId(latest.id)
      setDraft(structuredClone(latest.config))
    }
  }, [versions.data, versionId])

  const changes = useMemo(
    () => (selected && draft ? diffConfigs(selected.config, draft) : []),
    [selected, draft],
  )
  const nextVersion = (versions.data?.[0]?.version ?? 0) + 1
  const policyName = policies.data?.find((p) => p.id === policyId)?.name ?? ""

  const invalidReview = draft?.review !== undefined && !reviewSchema.safeParse(draft.review).success

  async function confirmSave() {
    if (!draft || invalidReview) return
    try {
      const created = await save.mutateAsync(draft)
      setConfirming(false)
      setVersionId(created.id)
      setDraft(structuredClone(created.config))
      setNotice(`v${created.version} 已生效（約 1 秒內套用到所有 worker）`)
      await active.refetch()
    } catch (e) {
      const detail = (e as { response?: { data?: { detail?: string } } }).response?.data?.detail
      setNotice(`儲存失敗：${detail ?? "請檢查設定"}`)
      setConfirming(false)
    }
  }

  if (policies.isLoading || schemas.isLoading) return <p className="policy-page">載入中…</p>
  if (!draft || !schemas.data) return <p className="policy-page">尚無策略版本。</p>

  const byStage = groupByStage(schemas.data)
  const compare = versions.data?.find((v) => v.id === compareId)

  return (
    <section className="policy-page" aria-labelledby="policy-title">
      <PageHeader id="policy-title" kicker="防禦設定" title="策略管理" />
      <div className="card policy-toolbar">
        <label>
          策略
          <select value={policyId} onChange={(e) => { setPolicyId(e.target.value); setVersionId(undefined) }}>
            {policies.data?.map((p) => <option key={p.id} value={p.id}>{p.name}</option>)}
          </select>
        </label>
        <label>
          版本
          <select value={versionId} onChange={(e) => {
            const v = versions.data?.find((x) => x.id === e.target.value)
            if (v) { setVersionId(v.id); setDraft(structuredClone(v.config)) }
          }}>
            {versions.data?.map((v) => (
              <option key={v.id} value={v.id}>
                v{v.version}{v.id === active.data?.version_id ? "（生效中）" : ""}
              </option>
            ))}
          </select>
        </label>
        <label>
          <GitCompare size={16} aria-hidden /> 比較版本
          <select value={compareId} onChange={(e) => setCompareId(e.target.value)}>
            <option value="">（不比較）</option>
            {versions.data?.filter((v) => v.id !== versionId).map((v) => (
              <option key={v.id} value={v.id}>v{v.version}</option>
            ))}
          </select>
        </label>
        <div className="policy-tabs" role="tablist">
          <button role="tab" aria-selected={tab === "form"} onClick={() => setTab("form")}>表單</button>
          <button role="tab" aria-selected={tab === "json"} onClick={() => setTab("json")}>進階（JSON）</button>
        </div>
      </div>

      {notice ? <p role="status" className="policy-notice"><CheckCircle2 size={16} aria-hidden />{notice}</p> : null}

      {compare ? (
        <DiffList title={`v${compare.version} → 目前編輯中`} items={diffConfigs(compare.config, draft)} />
      ) : null}

      {tab === "json" ? (
        <JsonEditor config={draft} disabled={!canEdit} onApply={setDraft} />
      ) : (
        <fieldset className="policy-form" disabled={!canEdit}>
          <section className="card policy-block">
            <h2 className="section-title">全域</h2>
            <div className="policy-field">
              <label htmlFor="fail_fast" className="policy-field__label">fail_fast（被擋即短路）</label>
              <input id="fail_fast" type="checkbox" role="switch" checked={draft.fail_fast}
                     onChange={(e) => setDraft({ ...draft, fail_fast: e.target.checked })} />
            </div>
            <div className="policy-field">
              <label htmlFor="on_error" className="policy-field__label">on_error（Guard 錯誤時）</label>
              <select id="on_error" value={draft.on_error}
                      onChange={(e) => setDraft({ ...draft, on_error: e.target.value as PolicyConfig["on_error"] })}>
                <option value="fail_closed">fail_closed（視為阻擋）</option>
                <option value="fail_open">fail_open（略過）</option>
              </select>
            </div>
          </section>
          <ReviewFields value={draft.review ?? defaultReviewPolicy(policyName)} guards={schemas.data}
                        onChange={(review) => setDraft({ ...draft, review })} />
          {byStage.map(([stage, items]) => (
            <section key={stage} className="card policy-block">
              <h2 className="section-title">{STAGE_LABELS[stage] ?? stage}</h2>
              {items.map((item) => (
                <GuardBlock key={item.name} item={item} config={draft} onChange={setDraft} />
              ))}
            </section>
          ))}
        </fieldset>
      )}

      {changes.length > 0 ? (
        <div className="policy-unsaved" role="region" aria-label="尚未儲存的變更">
          <AlertTriangle size={18} aria-hidden />
          <span>尚未儲存的變更：{changes.length} 項</span>
          <button type="button" onClick={() => selected && setDraft(structuredClone(selected.config))}>
            <Undo2 size={16} aria-hidden />捨棄
          </button>
          <button type="button" className="button-primary" disabled={!canEdit || invalidReview}
                  onClick={() => setConfirming(true)}>
            <Save size={16} aria-hidden />儲存為 v{nextVersion} 並啟用
          </button>
        </div>
      ) : null}

      {confirming ? (
        <div className="policy-dialog" role="dialog" aria-modal="true" aria-labelledby="confirm-title">
          <div className="card policy-dialog__panel">
            <h2 className="section-title" id="confirm-title">確認儲存 {policyName} v{nextVersion} 並啟用？</h2>
            <DiffList title="變更內容" items={changes} />
            <div className="policy-dialog__actions">
              <button type="button" onClick={() => setConfirming(false)}>取消</button>
              <button type="button" className="button-primary" onClick={confirmSave} disabled={save.isPending}>
                {save.isPending ? "儲存中…" : "確認"}
              </button>
            </div>
          </div>
        </div>
      ) : null}
    </section>
  )
}

function groupByStage(items: GuardSchemaItem[]): [string, GuardSchemaItem[]][] {
  const groups = new Map<string, GuardSchemaItem[]>()
  for (const item of items) groups.set(item.stage, [...(groups.get(item.stage) ?? []), item])
  return [...groups.entries()].sort(
    ([a], [b]) => STAGE_ORDER.indexOf(a) - STAGE_ORDER.indexOf(b))
}

function GuardBlock({ item, config, onChange }: {
  item: GuardSchemaItem; config: PolicyConfig; onChange: (c: PolicyConfig) => void
}) {
  const cfg = guardConfig(config, item.name)
  const enabled = Boolean(cfg?.enabled ?? false) // 未列出視為停用
  const [open, setOpen] = useState(false)
  const fields = guardFields(item)
  return (
    <div className={`policy-guard ${enabled ? "" : "policy-guard--off"}`} data-guard={item.name}>
      <div className="policy-guard__head">
        <input id={`${item.name}-enabled`} type="checkbox" role="switch" checked={enabled}
               aria-label={`${GUARD_LABELS[item.name] ?? item.name} 啟用`}
               onChange={(e) => onChange(setGuardValue(config, item.name, "enabled", e.target.checked))} />
        <label htmlFor={`${item.name}-enabled`}>
          <strong>{GUARD_LABELS[item.name] ?? item.name}</strong>
          <code>{item.name}</code>
        </label>
        {fields.length > 0 ? (
          <button type="button" aria-expanded={open} onClick={() => setOpen(!open)}>
            {open ? "收合" : "設定"}
          </button>
        ) : null}
      </div>
      {open ? (
        <div className="policy-guard__fields">
          {fields.map((spec) => (
            <FieldInput key={spec.key} guard={item.name} spec={spec} value={cfg?.[spec.key]}
                        onChange={(v) => onChange(setGuardValue(config, item.name, spec.key, v))} />
          ))}
        </div>
      ) : null}
    </div>
  )
}

function DiffList({ title, items }: { title: string; items: DiffItem[] }) {
  return (
    <section className="card policy-block policy-diff" aria-label={title}>
      <h3>{title}（{items.length} 項）</h3>
      {items.length === 0 ? <p>沒有差異。</p> : (
        <table>
          <thead><tr><th scope="col">欄位</th><th scope="col">原本</th><th scope="col">變更後</th></tr></thead>
          <tbody>
            {items.map((d) => (
              <tr key={d.path}>
                <td><code>{d.path}</code></td>
                <td>{JSON.stringify(d.before) ?? "（無）"}</td>
                <td>{JSON.stringify(d.after) ?? "（無）"}</td>
              </tr>
            ))}
          </tbody>
        </table>
      )}
    </section>
  )
}

function JsonEditor({ config, disabled, onApply }: {
  config: PolicyConfig; disabled: boolean; onApply: (c: PolicyConfig) => void
}) {
  const [text, setText] = useState(() => JSON.stringify(config, null, 2))
  const [error, setError] = useState("")
  useEffect(() => setText(JSON.stringify(config, null, 2)), [config])
  return (
    <section className="card policy-json">
      <label htmlFor="policy-json">策略 JSON（套用後仍需儲存；後端會再以各 Guard 的設定模型驗證）</label>
      <textarea id="policy-json" value={text} rows={24} spellCheck={false} disabled={disabled}
                aria-invalid={Boolean(error)} onChange={(e) => setText(e.target.value)} />
      {error ? <p role="alert" className="policy-field__error">{error}</p> : null}
      <button type="button" disabled={disabled} onClick={() => {
        const parsed = parseJsonWithLine(text)
        if (parsed.error) return setError(parsed.error)
        const value = parsed.value as Partial<PolicyConfig>
        if (typeof value !== "object" || value === null || typeof value.stages !== "object") {
          return setError("缺少 stages 物件")
        }
        if (value.review !== undefined) {
          const review = reviewSchema.safeParse(value.review)
          if (!review.success) {
            return setError("人工審查設定無效，請確認處置模式、欄位型態與 0 到 1 的門檻")
          }
          value.review = review.data
        }
        setError("")
        onApply(value as PolicyConfig)
      }}>套用 JSON</button>
    </section>
  )
}

export default Policies
