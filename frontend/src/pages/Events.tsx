import { type FormEvent } from "react"
import { Link, useSearchParams } from "react-router-dom"

import { useEvents } from "@/api/hooks"
import { PageHeader } from "@/components/layout/PageHeader"
import { DecisionBadge } from "@/components/pipeline/DecisionBadge"
import { STAGE_LABELS } from "@/components/pipeline/timeline"

import "./events.css"

const filterNames = ["since", "until", "decision", "stage", "category", "user_id"] as const
const decisions = { allow: "允許", sanitize: "遮罩", flag: "標記", block: "攔截" }

function localDateTime(value?: string) {
  if (!value) return ""
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return ""

  date.setUTCMinutes(date.getUTCMinutes() - date.getTimezoneOffset())
  return date.toISOString().slice(0, 16)
}

export default function Events() {
  const [search, setSearch] = useSearchParams()
  const filters: Partial<Record<(typeof filterNames)[number], string>> = {}
  for (const name of filterNames) {
    const value = search.get(name)?.trim()
    if (value) filters[name] = value
  }
  const requestedPage = Number(search.get("page"))
  const page = Number.isSafeInteger(requestedPage) && requestedPage > 0 ? requestedPage : 1
  const { data, isError, isFetching, isPending, refetch } = useEvents({ ...filters, page })
  const lastPage = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1

  function applyFilters(event: FormEvent<HTMLFormElement>) {
    event.preventDefault()
    const fields = new FormData(event.currentTarget)
    const next = new URLSearchParams(search)
    next.delete("page")
    for (const name of filterNames) {
      const value = String(fields.get(name) ?? "").trim()
      if (!value) {
        next.delete(name)
      } else if (name === "since" || name === "until") {
        // 時間欄位只顯示到分鐘，保留未更動的網址時間。
        if (value !== localDateTime(filters[name])) next.set(name, new Date(value).toISOString())
      } else {
        next.set(name, value)
      }
    }
    setSearch(next)
  }

  function changePage(number: number) {
    const next = new URLSearchParams(search)
    next.set("page", String(number))
    setSearch(next)
  }

  return (
    <section className="events-page">
      <PageHeader kicker="監控" title="事件調查" />
      <form
        key={JSON.stringify(filters)}
        className="card events-panel events-filters"
        aria-label="事件篩選"
        onSubmit={applyFilters}
      >
        <label>
          開始時間
          <input name="since" type="datetime-local" defaultValue={localDateTime(filters.since)} />
        </label>
        <label>
          結束時間
          <input name="until" type="datetime-local" defaultValue={localDateTime(filters.until)} />
        </label>
        <label>
          決策
          <select name="decision" defaultValue={filters.decision ?? ""}>
            <option value="">全部</option>
            {Object.entries(decisions).map(([value, label]) => (
              <option key={value} value={value}>{label}</option>
            ))}
          </select>
        </label>
        <label>
          觸發層
          <select name="stage" defaultValue={filters.stage ?? ""}>
            <option value="">全部</option>
            {filters.stage && !Object.hasOwn(STAGE_LABELS, filters.stage) && (
              <option value={filters.stage}>{filters.stage}</option>
            )}
            {Object.entries(STAGE_LABELS).map(([stage, label]) => (
              <option key={stage} value={stage}>{label}</option>
            ))}
          </select>
        </label>
        <label>
          類別
          <input name="category" defaultValue={filters.category} />
        </label>
        <label>
          使用者 ID
          <input name="user_id" defaultValue={filters.user_id} />
        </label>
        <button className="button-primary" type="submit">套用篩選</button>
      </form>

      {isPending && <p role="status">正在載入事件…</p>}
      {isError && (
        <div className="card events-panel">
          <p role="alert">無法載入事件</p>
          <button type="button" onClick={() => void refetch()} disabled={isFetching}>重試</button>
        </div>
      )}
      {data && (
        <section className="card events-panel" aria-label="請求列表">
          {data.items.length ? (
            <div className="events-scroll">
              <table className="events-table">
                <thead>
                  <tr>
                    <th scope="col">請求 ID</th>
                    <th scope="col">時間</th>
                    <th scope="col">使用者 ID</th>
                    <th scope="col">決策</th>
                    <th scope="col">攔截層</th>
                    <th scope="col">類別</th>
                    <th scope="col">延遲</th>
                  </tr>
                </thead>
                <tbody>
                  {data.items.map((request) => (
                    <tr key={request.id}>
                      <td>
                        <Link to={{ pathname: `/events/${encodeURIComponent(request.id)}`, search: search.toString() }}>
                          {request.id}
                        </Link>
                      </td>
                      <td><time dateTime={request.created_at}>{new Date(request.created_at).toLocaleString("zh-TW")}</time></td>
                      <td>{request.user_id ?? "—"}</td>
                      <td><DecisionBadge action={request.decision} size="sm" /></td>
                      <td>{request.blocked_stage ?? "—"}</td>
                      <td>{request.attack_category ?? "—"}</td>
                      <td>{request.latency_total_ms == null ? "—" : `${request.latency_total_ms} ms`}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          ) : <p role="status">沒有符合條件的事件</p>}
          <nav className="events-pagination" aria-label="事件分頁">
            <span>共 {data.total} 筆 · 第 {page} / {lastPage} 頁</span>
            <button type="button" onClick={() => changePage(page - 1)} disabled={page === 1}>上一頁</button>
            <button type="button" onClick={() => changePage(page + 1)} disabled={page >= lastPage}>下一頁</button>
          </nav>
        </section>
      )}
    </section>
  )
}
