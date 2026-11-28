import { ChevronDown, ChevronRight } from "lucide-react"
import { Fragment, useState } from "react"

import { useAuditLogFacets, useAuditLogs } from "@/api/auditLogs"
import type { AuditLog, AuditSnapshot, AuditValue } from "@/api/types"
import { PageHeader } from "@/components/layout/PageHeader"
import { auditActionLabel } from "@/pages/auditActionLabels"

import "./audit-logs.css"
import "./flywheel.css"

type Range = "all" | "today" | "7" | "30"

function rangeStart(range: Range) {
  if (range === "all") return undefined
  const now = new Date()
  if (range === "today") now.setHours(0, 0, 0, 0)
  else now.setDate(now.getDate() - Number(range))
  return now.toISOString()
}

type Value = AuditValue | undefined

function isSnapshot(value: Value): value is AuditSnapshot {
  return value !== null && typeof value === "object" && !Array.isArray(value)
}

function sameValue(before: Value, after: Value): boolean {
  if (before === after) return true
  if (Array.isArray(before) && Array.isArray(after)) {
    return before.length === after.length && before.every((value, index) => sameValue(value, after[index]))
  }
  if (isSnapshot(before) && isSnapshot(after)) {
    const keys = Object.keys(before)
    return keys.length === Object.keys(after).length
      && keys.every((key) => Object.hasOwn(after, key) && sameValue(before[key], after[key]))
  }
  return false
}

interface Change {
  path: string[]
  before: Value
  after: Value
}

function fieldChanges(before: AuditSnapshot, after: AuditSnapshot, parent: string[] = []): Change[] {
  const keys = new Set([...Object.keys(before), ...Object.keys(after)])
  return [...keys].flatMap((key) => {
    const path = [...parent, key]
    const oldValue = Object.hasOwn(before, key) ? before[key] : undefined
    const newValue = Object.hasOwn(after, key) ? after[key] : undefined
    if (sameValue(oldValue, newValue)) return []
    if (isSnapshot(oldValue) && isSnapshot(newValue)) return fieldChanges(oldValue, newValue, path)
    if (isSnapshot(oldValue) && newValue === undefined && Object.keys(oldValue).length) {
      return fieldChanges(oldValue, {}, path)
    }
    if (isSnapshot(newValue) && oldValue === undefined && Object.keys(newValue).length) {
      return fieldChanges({}, newValue, path)
    }
    return [{ path, before: oldValue, after: newValue }]
  })
}

function AuditDiff({ before, after }: Pick<AuditLog, "before" | "after">) {
  const changes = fieldChanges(before ?? {}, after ?? {})
  return (
    <div className="audit-logs-diff">
      {before === null && after !== null && <strong className="audit-logs-after">新增</strong>}
      {after === null && before !== null && <strong className="audit-logs-before">刪除</strong>}
      {changes.length > 0 && (
        <dl aria-label="欄位變動">
          {changes.map((change) => (
            <div key={JSON.stringify(change.path)}>
              <dt><code>{change.path.join(".")}</code></dt>
              <dd>
                <del className="audit-logs-before" aria-label="舊值">{JSON.stringify(change.before) ?? "—"}</del>
                <ins className="audit-logs-after" aria-label="新值">{JSON.stringify(change.after) ?? "—"}</ins>
              </dd>
            </div>
          ))}
        </dl>
      )}
      {!changes.length && (before === null) === (after === null) && <p>沒有欄位變動。</p>}
    </div>
  )
}

export default function AuditLogs() {
  const [action, setAction] = useState("")
  const [target, setTarget] = useState("")
  const [time, setTime] = useState<{ range: Range; since?: string }>({ range: "all" })
  const [expanded, setExpanded] = useState<number | null>(null)
  const facets = useAuditLogFacets()
  const logs = useAuditLogs({ action: action || undefined, target_type: target || undefined, since: time.since })
  const items = logs.data?.pages.flatMap((page) => page.items) ?? []

  function toggle(id: number) {
    setExpanded((current) => current === id ? null : id)
  }

  return (
    <div className="audit-logs-page">
      <PageHeader kicker="監控" title="稽核紀錄" />
      <section className="card flywheel-panel" aria-label="管理操作紀錄">
        <div className="audit-logs-filters">
          <label>動作
            <select value={action} onChange={(event) => { setAction(event.target.value); setExpanded(null) }}>
              <option value="">全部動作</option>
              {facets.data?.actions.map((value) => <option key={value} value={value}>{auditActionLabel(value)}</option>)}
            </select>
          </label>
          <label>對象類型
            <select value={target} onChange={(event) => { setTarget(event.target.value); setExpanded(null) }}>
              <option value="">全部類型</option>
              {facets.data?.target_types.map((value) => <option key={value} value={value}>{value}</option>)}
            </select>
          </label>
          <label>時間範圍
            <select value={time.range} onChange={(event) => {
              const range = event.target.value as Range
              setTime({ range, since: rangeStart(range) })
              setExpanded(null)
            }}>
              <option value="today">今天</option>
              <option value="7">7 天</option>
              <option value="30">30 天</option>
              <option value="all">全部</option>
            </select>
          </label>
        </div>
        {facets.isError && <p role="alert">讀取篩選選項失敗。</p>}
        {logs.isPending && <p role="status">正在讀取稽核紀錄…</p>}
        {logs.isError && <p role="alert">{logs.isFetchNextPageError ? "載入更多紀錄失敗，請重試。" : "讀取稽核紀錄失敗。"}</p>}
        {logs.isSuccess && !items.length && <p>沒有符合條件的稽核紀錄。</p>}
        {items.length > 0 && (
          <div className="flywheel-table-wrap">
            <table className="flywheel-table audit-logs-table">
              <thead>
                <tr>{["時間", "操作者", "動作", "對象類型", "對象 ID"].map(
                  (label) => <th key={label} scope="col">{label}</th>,
                )}</tr>
              </thead>
              <tbody>
                {items.map((item) => {
                  const open = expanded === item.id
                  const Icon = open ? ChevronDown : ChevronRight
                  return (
                    <Fragment key={item.id}>
                      <tr className="audit-logs-row" data-expanded={open} onClick={() => toggle(item.id)}>
                        <td><time dateTime={item.created_at}>{new Date(item.created_at).toLocaleString("zh-TW")}</time></td>
                        <td>{item.actor_username ?? item.actor_id ?? "系統"}</td>
                        <td>
                          <button type="button" className="button-secondary" aria-expanded={open}>
                            <Icon size={15} aria-hidden="true" />{auditActionLabel(item.action)}
                          </button>
                        </td>
                        <td>{item.target_type}</td>
                        <td><code>{item.target_id ?? "—"}</code></td>
                      </tr>
                      {open && <tr><td colSpan={5}><AuditDiff before={item.before} after={item.after} /></td></tr>}
                    </Fragment>
                  )
                })}
              </tbody>
            </table>
          </div>
        )}
        {logs.hasNextPage && (
          <button
            className="button-secondary audit-logs-more" type="button" disabled={logs.isFetching}
            onClick={() => void logs.fetchNextPage()}
          >{logs.isFetchingNextPage ? "載入中…" : "載入更多"}</button>
        )}
      </section>
    </div>
  )
}
