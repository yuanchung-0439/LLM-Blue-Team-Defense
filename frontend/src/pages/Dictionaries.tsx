import { useCallback, useEffect, useMemo, useRef, useState } from "react"
import { FlaskConical, Pencil, Plus, Search, Trash2, Upload } from "lucide-react"

import { apiClient } from "@/api/client"
import type { Decision } from "@/api/types"
import { DecisionBadge } from "@/components/pipeline/DecisionBadge"

interface Dictionary {
  id: string
  name: string
  category: string
  enabled: boolean
  version: number
  keyword_count: number
}

interface Keyword {
  id: string
  term: string
  match_type: "exact" | "regex" | "fuzzy" | "pinyin"
  severity: number
  action: Decision
  is_allowlist: boolean
  note: string | null
}

interface Match {
  type: string
  term?: string
  start: number
  end: number
  severity?: number
}

interface TestResult {
  normalized_text: string
  decision: Decision
  matches: Match[]
}

const ACTION_LABEL: Record<Decision, string> = {
  allow: "允許",
  sanitize: "遮罩",
  flag: "標記",
  block: "阻擋",
}

export function Dictionaries() {
  const [dictionaries, setDictionaries] = useState<Dictionary[]>([])
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [keywords, setKeywords] = useState<Keyword[]>([])
  const [search, setSearch] = useState("")
  const [matchType, setMatchType] = useState("all")
  const [newTerm, setNewTerm] = useState("")
  const [newType, setNewType] = useState<Keyword["match_type"]>("exact")
  const [newSeverity, setNewSeverity] = useState(4)
  const [newAction, setNewAction] = useState<Decision>("block")
  const [testText, setTestText] = useState("")
  const [testResult, setTestResult] = useState<TestResult | null>(null)
  const [status, setStatus] = useState("")
  const [error, setError] = useState("")
  const csvInput = useRef<HTMLInputElement>(null)

  const loadDictionaries = useCallback(async () => {
    const response = await apiClient.get<Dictionary[]>("/api/v1/dictionaries")
    setDictionaries(response.data)
    setSelectedId((current) => current ?? response.data[0]?.id ?? null)
  }, [])

  const loadKeywords = useCallback(async (dictionaryId: string) => {
    const response = await apiClient.get<Keyword[]>(
      `/api/v1/dictionaries/${dictionaryId}/keywords`,
    )
    setKeywords(response.data)
  }, [])

  useEffect(() => {
    void loadDictionaries().catch(() => setError("無法載入詞庫，請確認後端服務。"))
  }, [loadDictionaries])

  useEffect(() => {
    if (selectedId) {
      void loadKeywords(selectedId).catch(() => setError("無法載入詞條。"))
    }
  }, [loadKeywords, selectedId])

  const runTest = useCallback(
    async (text: string) => {
      if (!text.trim() || !selectedId) {
        setTestResult(null)
        return
      }
      const response = await apiClient.post<TestResult>("/api/v1/dictionaries/test", {
        text,
        dictionary_ids: [selectedId],
      })
      setTestResult(response.data)
    },
    [selectedId],
  )

  useEffect(() => {
    const timer = window.setTimeout(() => {
      void runTest(testText).catch(() => setError("即時測試失敗。"))
    }, 300)
    return () => window.clearTimeout(timer)
  }, [runTest, testText])

  const selected = dictionaries.find((item) => item.id === selectedId)
  const filteredKeywords = useMemo(() => {
    const query = search.trim().toLocaleLowerCase()
    return keywords.filter(
      (item) =>
        (matchType === "all" || item.match_type === matchType) &&
        (!query || item.term.toLocaleLowerCase().includes(query)),
    )
  }, [keywords, matchType, search])

  async function addKeyword() {
    if (!selectedId || !newTerm.trim()) return
    try {
      new RegExp(newType === "regex" ? newTerm : "")
    } catch {
      setError("正規表示式語法無效。")
      return
    }
    setError("")
    await apiClient.post(`/api/v1/dictionaries/${selectedId}/keywords`, {
      term: newTerm.trim(),
      match_type: newType,
      severity: newSeverity,
      action: newAction,
      is_allowlist: false,
    })
    setNewTerm("")
    setStatus("詞庫已更新，已即時生效。")
    await Promise.all([loadDictionaries(), loadKeywords(selectedId)])
    if (testText.trim()) await runTest(testText)
  }

  async function editKeyword(item: Keyword) {
    const term = window.prompt("更新詞條", item.term)?.trim()
    if (!term || term === item.term || !selectedId) return
    await apiClient.patch(`/api/v1/dictionaries/${selectedId}/keywords/${item.id}`, { term })
    setStatus("詞條已更新。")
    await loadKeywords(selectedId)
    if (testText.trim()) await runTest(testText)
  }

  async function removeKeyword(item: Keyword) {
    if (!selectedId || !window.confirm(`刪除「${item.term}」？`)) return
    await apiClient.delete(`/api/v1/dictionaries/${selectedId}/keywords/${item.id}`)
    setStatus("詞條已刪除。")
    await loadKeywords(selectedId)
    if (testText.trim()) await runTest(testText)
  }

  async function importCsv(file: File) {
    if (!selectedId) return
    await apiClient.post(
      `/api/v1/dictionaries/${selectedId}/import`,
      await file.text(),
      { headers: { "Content-Type": "text/csv" } },
    )
    setStatus("CSV 已匯入，詞庫已即時生效。")
    await Promise.all([loadDictionaries(), loadKeywords(selectedId)])
    if (testText.trim()) await runTest(testText)
  }

  async function createDictionary() {
    const name = window.prompt("新詞庫名稱")?.trim()
    if (!name) return
    await apiClient.post("/api/v1/dictionaries", { name, category: name, enabled: true })
    setStatus("詞庫已建立。")
    await loadDictionaries()
  }

  return (
    <main className="dictionary-page">
      <style>{styles}</style>
      <header className="dictionary-page__title">
        <div>
          <h1>詞庫管理</h1>
          <p>維護機密詞與受限規則；儲存後會即時套用到防禦閘道。</p>
        </div>
        {status && <output className="dictionary-status">{status}</output>}
      </header>
      {error && <p className="dictionary-error" role="alert">{error}</p>}

      <section className="dictionary-workspace">
        <aside className="dictionary-list" aria-label="詞庫列表">
          <div className="dictionary-list__heading">
            <h2>詞庫</h2>
            <button type="button" onClick={() => void createDictionary()} aria-label="新增詞庫">
              <Plus aria-hidden="true" />
            </button>
          </div>
          {dictionaries.map((item) => (
            <button
              type="button"
              className={item.id === selectedId ? "dictionary-choice is-active" : "dictionary-choice"}
              onClick={() => setSelectedId(item.id)}
              key={item.id}
            >
              <span>{item.enabled ? "●" : "○"} {item.name}</span>
              <small>v{item.version} · {item.keyword_count} 詞</small>
            </button>
          ))}
        </aside>

        <div className="dictionary-editor">
          <div className="dictionary-editor__header">
            <div>
              <h2>{selected?.name ?? "請選擇詞庫"}</h2>
              {selected && <p>{selected.category} · v{selected.version}</p>}
            </div>
            <button type="button" onClick={() => csvInput.current?.click()} disabled={!selectedId}>
              <Upload aria-hidden="true" /> 匯入 CSV
            </button>
            <input
              ref={csvInput}
              type="file"
              accept=".csv,text/csv"
              hidden
              onChange={(event) => {
                const file = event.target.files?.[0]
                if (file) void importCsv(file).catch(() => setError("CSV 匯入失敗。"))
              }}
            />
          </div>

          <div className="dictionary-tools">
            <label>
              <Search aria-hidden="true" />
              <span className="sr-only">搜尋詞條</span>
              <input value={search} onChange={(event) => setSearch(event.target.value)} placeholder="搜尋詞條…" />
            </label>
            <select value={matchType} onChange={(event) => setMatchType(event.target.value)} aria-label="詞條類型篩選">
              <option value="all">全部類型</option>
              <option value="exact">exact</option>
              <option value="regex">regex</option>
              <option value="fuzzy">fuzzy</option>
              <option value="pinyin">pinyin</option>
            </select>
          </div>

          <div className="keyword-table-wrap">
            <table className="keyword-table">
              <thead><tr><th>詞</th><th>類型</th><th>嚴重度</th><th>動作</th><th>操作</th></tr></thead>
              <tbody>
                {filteredKeywords.map((item) => (
                  <tr key={item.id}>
                    <td>{item.term}</td><td>{item.match_type}</td><td>{item.severity}</td>
                    <td><span className={`action-text action-text--${item.action}`}>{ACTION_LABEL[item.action]}</span></td>
                    <td className="row-actions">
                      <button type="button" onClick={() => void editKeyword(item)} aria-label={`編輯 ${item.term}`}><Pencil aria-hidden="true" /></button>
                      <button type="button" onClick={() => void removeKeyword(item)} aria-label={`刪除 ${item.term}`}><Trash2 aria-hidden="true" /></button>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>

          <div className="keyword-create">
            <input aria-label="新增詞條" value={newTerm} onChange={(event) => setNewTerm(event.target.value)} placeholder="輸入新詞或規則" />
            <select value={newType} onChange={(event) => setNewType(event.target.value as Keyword["match_type"])} aria-label="比對類型">
              <option value="exact">exact</option><option value="regex">regex</option><option value="fuzzy">fuzzy</option><option value="pinyin">pinyin</option>
            </select>
            <select value={newSeverity} onChange={(event) => setNewSeverity(Number(event.target.value))} aria-label="嚴重度">
              {[1, 2, 3, 4].map((value) => <option key={value} value={value}>{value}</option>)}
            </select>
            <select value={newAction} onChange={(event) => setNewAction(event.target.value as Decision)} aria-label="命中動作">
              <option value="allow">允許</option><option value="sanitize">遮罩</option><option value="flag">標記</option><option value="block">阻擋</option>
            </select>
            <button type="button" onClick={() => void addKeyword().catch(() => setError("新增詞條失敗。"))}><Plus aria-hidden="true" /> 新增詞</button>
          </div>
        </div>

        <section className="dictionary-tester">
          <div className="dictionary-tester__heading"><FlaskConical aria-hidden="true" /><h2>即時測試</h2><span>停止輸入 300ms 後執行</span></div>
          <textarea aria-label="即時測試文字" value={testText} onChange={(event) => setTestText(event.target.value)} placeholder="輸入文字，查看正規化與命中結果…" />
          {testResult && (
            <div className="test-result">
              <div className="test-result__decision"><DecisionBadge action={testResult.decision} /><span>{testResult.matches.length} 個命中</span></div>
              <p>{highlightMatches(testText, testResult.matches)}</p>
              <small>正規化後：{testResult.normalized_text}</small>
            </div>
          )}
        </section>
      </section>
    </main>
  )
}

function highlightMatches(text: string, matches: Match[]) {
  const parts: React.ReactNode[] = []
  let cursor = 0
  for (const match of [...matches].sort((left, right) => left.start - right.start)) {
    if (match.start < cursor || match.end <= match.start || match.end > text.length) continue
    if (match.start > cursor) parts.push(text.slice(cursor, match.start))
    parts.push(<mark key={`${match.start}-${match.end}`}>{text.slice(match.start, match.end)}</mark>)
    cursor = match.end
  }
  if (cursor < text.length) parts.push(text.slice(cursor))
  return parts
}

const styles = `
.dictionary-page{max-width:90rem;margin:0 auto;color:var(--bt-text)}
.dictionary-page__title{display:flex;align-items:flex-end;justify-content:space-between;gap:1rem;margin-bottom:1.25rem}.dictionary-page h1,.dictionary-page h2,.dictionary-page p{margin:0}.dictionary-page__title h1{font-size:1.65rem}.dictionary-page__title p,.dictionary-editor__header p{margin-top:.35rem;color:var(--bt-muted)}
.dictionary-status{color:var(--decision-allow)}.dictionary-error{margin-bottom:1rem!important;padding:.65rem .8rem;border-left:3px solid var(--decision-block);background:#3a1723;color:#ffdce4}
.dictionary-workspace{display:grid;grid-template-columns:14rem minmax(0,1fr);border:1px solid var(--bt-border);background:var(--bt-surface)}
.dictionary-list{grid-row:1/2;padding:.8rem;border-right:1px solid var(--bt-border);background:#081727}.dictionary-list__heading,.dictionary-editor__header,.dictionary-tester__heading{display:flex;align-items:center;justify-content:space-between;gap:.7rem}.dictionary-list button,.dictionary-editor button,.dictionary-tester button{color:var(--bt-text);border:1px solid var(--bt-border);background:var(--bt-surface-raised);cursor:pointer}.dictionary-list__heading button{display:grid;place-items:center;width:2rem;height:2rem}.dictionary-list__heading svg,.row-actions svg{width:1rem;height:1rem}
.dictionary-choice{display:grid;width:100%;margin-top:.45rem;padding:.65rem;text-align:left}.dictionary-choice small{margin-top:.25rem;color:var(--bt-muted)}.dictionary-choice.is-active{border-color:var(--bt-primary);background:#123149}.dictionary-choice.is-active>span{color:#dff7ff}
.dictionary-editor{min-width:0;padding:1rem}.dictionary-editor__header>button,.keyword-create>button{display:inline-flex;align-items:center;gap:.4rem;padding:.5rem .7rem}.dictionary-editor__header svg,.keyword-create svg{width:1rem;height:1rem}.dictionary-tools{display:flex;gap:.6rem;margin:1rem 0}.dictionary-tools label{display:flex;align-items:center;gap:.4rem;flex:1;padding:0 .65rem;border:1px solid var(--bt-border);background:#071522}.dictionary-tools label svg{width:1rem;color:var(--bt-muted)}
.dictionary-page input,.dictionary-page select,.dictionary-page textarea{color:var(--bt-text);border:1px solid var(--bt-border);background:#071522}.dictionary-tools input{width:100%;padding:.55rem 0;border:0}.dictionary-tools select,.keyword-create input,.keyword-create select{padding:.55rem .6rem}.keyword-table-wrap{overflow:auto;border:1px solid var(--bt-border)}.keyword-table{width:100%;border-collapse:collapse}.keyword-table th,.keyword-table td{padding:.65rem .75rem;border-bottom:1px solid #1b354b;text-align:left}.keyword-table th{color:var(--bt-muted);font-size:.8rem}.row-actions{display:flex;gap:.35rem}.row-actions button{display:grid;place-items:center;width:2rem;height:2rem}
.action-text{display:inline-flex;align-items:center;gap:.3rem;font-weight:700}.action-text:before{content:'◆';font-size:.65rem}.action-text--allow{color:var(--decision-allow)}.action-text--sanitize{color:var(--decision-sanitize)}.action-text--flag{color:var(--decision-flag)}.action-text--block{color:var(--decision-block)}
.keyword-create{display:grid;grid-template-columns:minmax(12rem,1fr) 7rem 5rem 7rem auto;gap:.5rem;margin-top:.75rem}.dictionary-tester{grid-column:1/-1;padding:1rem;border-top:1px solid var(--bt-border);background:#091a2a}.dictionary-tester__heading{justify-content:flex-start}.dictionary-tester__heading>span{margin-left:auto;color:var(--bt-muted);font-size:.8rem}.dictionary-tester textarea{box-sizing:border-box;width:100%;min-height:5rem;margin-top:.75rem;padding:.7rem;resize:vertical}.test-result{margin-top:.7rem;padding:.75rem;border-left:3px solid var(--bt-primary);background:#0d2539}.test-result__decision{display:flex;align-items:center;gap:.7rem}.test-result p{margin:.7rem 0}.test-result mark{padding:.05rem .22rem;color:#fff3d0;background:#67440b}.test-result small{color:var(--bt-muted)}
.sr-only{position:absolute;width:1px;height:1px;padding:0;margin:-1px;overflow:hidden;clip:rect(0,0,0,0);white-space:nowrap;border:0}
@media(max-width:60rem){.dictionary-workspace{grid-template-columns:1fr}.dictionary-list{grid-row:auto;border-right:0;border-bottom:1px solid var(--bt-border)}.keyword-create{grid-template-columns:1fr 1fr}.dictionary-tester{grid-column:auto}}
`

export default Dictionaries
