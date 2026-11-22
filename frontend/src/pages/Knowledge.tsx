import { useQueryClient } from "@tanstack/react-query"
import { useCallback, useEffect, useState } from "react"

import {
  DOCUMENTS_KEY, documentKey, useDocument, useDocumentAction, useDocuments,
  type DocumentAction, type DocumentStatus, type KnowledgeDocument,
} from "@/api/knowledge"
import type { Decision } from "@/api/types"
import { ChunkText } from "@/components/knowledge/ChunkText"
import { DocumentPoller } from "@/components/knowledge/DocumentPoller"
import { UploadDocumentDialog } from "@/components/knowledge/UploadDocumentDialog"
import { ConfirmDialog } from "@/components/layout/ConfirmDialog"
import { PageHeader } from "@/components/layout/PageHeader"
import { DecisionBadge } from "@/components/pipeline/DecisionBadge"
import { ignoreShortcut } from "@/lib/shortcuts"
import { useAuthStore } from "@/stores/auth"

import "./flywheel.css"
import "./knowledge.css"

const statuses: Record<DocumentStatus, { label: string; action: Decision }> = {
  processing: { label: "處理中", action: "sanitize" },
  ready: { label: "可檢索", action: "allow" },
  quarantined: { label: "已隔離", action: "flag" },
  failed: { label: "失敗", action: "block" },
}
const statusOrder = Object.keys(statuses) as DocumentStatus[]
const sourceLabels = { seed: "種子資料", manual: "手動輸入", upload: "檔案上傳" }
const confirmations: Record<DocumentAction, { title: string; description: string; confirmLabel: string }> = {
  release: {
    title: "解除隔離", confirmLabel: "確認解除",
    description: "解除後，檢索時仍會逐塊掃描並移除被標記的分塊。",
  },
  quarantine: {
    title: "手動隔離", confirmLabel: "確認隔離",
    description: "隔離後，這份文件將暫停提供檢索。",
  },
  delete: {
    title: "刪除文件", confirmLabel: "確認刪除",
    description: "文件與所有分塊將永久刪除。",
  },
}

function StatusBadge({ status }: { status: DocumentStatus }) {
  const { label, action } = statuses[status]
  return <DecisionBadge label={label} action={action} size="sm" />
}

function DocumentTable({ documents, selectedId, onSelect }: {
  documents: KnowledgeDocument[]
  selectedId: string | null
  onSelect: (id: string) => void
}) {
  return (
    <div className="flywheel-table-wrap">
      <table className="flywheel-table knowledge-table">
        <thead>
          <tr>{["標題", "來源", "狀態", "信任分數", "分塊", "ACL", "建立者", "建立時間"].map(
            (label) => <th key={label} scope="col">{label}</th>,
          )}</tr>
        </thead>
        <tbody>
          {documents.map((doc) => (
            <tr key={doc.id} data-selected={selectedId === doc.id}>
              <td>
                <button
                  type="button" className="button-secondary" aria-pressed={selectedId === doc.id}
                  onClick={() => onSelect(doc.id)}
                >{doc.title}</button>
              </td>
              <td>{sourceLabels[doc.source]}</td>
              <td><StatusBadge status={doc.status} /></td>
              <td>
                <div className={doc.trust_score < 0.5 ? "knowledge-trust knowledge-warning" : "knowledge-trust"}>
                  <span>{Math.round(doc.trust_score * 100)}%</span>
                  <span className="knowledge-trust-track" aria-hidden="true">
                    <span style={{ width: `${doc.trust_score * 100}%` }} />
                  </span>
                </div>
              </td>
              <td>{doc.chunk_count} 塊 · 標記 {doc.flagged_chunks} 塊</td>
              <td><span className="knowledge-tags">
                {doc.acl_roles === null ? "全部" : doc.acl_roles.map((role) => (
                  <span className="knowledge-tag" key={role}>{role}</span>
                ))}
              </span></td>
              <td>{doc.created_by ?? "—"}</td>
              <td><time dateTime={doc.created_at}>{new Date(doc.created_at).toLocaleString("zh-TW")}</time></td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  )
}

function DocumentDetails({ id, canWrite, onClose, onAction }: {
  id: string
  canWrite: boolean
  onClose: () => void
  onAction: (action: DocumentAction, document: KnowledgeDocument) => void
}) {
  const query = useDocument(id)
  const doc = query.data
  return (
    <section className="card flywheel-panel" aria-label="文件詳情">
      <div className="knowledge-detail-heading">
        <h2 className="section-title">{doc?.title ?? "文件詳情"}</h2>
        <button type="button" className="button-secondary" onClick={onClose}>關閉詳情</button>
      </div>
      {query.isPending && <p role="status">正在載入文件詳情…</p>}
      {query.isError && <p role="alert">無法載入文件詳情 <button type="button" className="button-secondary" onClick={() => void query.refetch()}>重試</button></p>}
      {doc && <>
        <div className="knowledge-detail-heading">
          <StatusBadge status={doc.status} />
          {canWrite && <div className="flywheel-actions">
            {doc.status === "quarantined" && <button type="button" className="button-secondary" onClick={() => onAction("release", doc)}>解除隔離</button>}
            {doc.status === "ready" && <button type="button" className="button-secondary" onClick={() => onAction("quarantine", doc)}>手動隔離</button>}
            <button type="button" className="button-secondary" onClick={() => onAction("delete", doc)}>刪除</button>
          </div>}
        </div>
        {doc.status === "quarantined" && (
          <p className="knowledge-notice">隔離原因：{doc.error || (doc.flagged_chunks
            ? `疑似注入或由管理員手動隔離。已標記 ${doc.flagged_chunks} 個可疑分塊。`
            : "文件已手動隔離，暫停提供檢索。")}</p>
        )}
        {doc.status === "failed" && doc.error && <p role="alert">{doc.error}</p>}
        {!doc.chunks.length && <p className="flywheel-muted">目前沒有可顯示的分塊。</p>}
        {doc.chunks.map((chunk) => (
          <article key={chunk.id} className={chunk.flagged ? "knowledge-chunk knowledge-chunk--flagged" : "knowledge-chunk"}>
            <header className="knowledge-chunk-heading">
              <h3>分塊 {chunk.index + 1}</h3>
              {chunk.flagged && <DecisionBadge action="flag" label="疑似注入" size="sm" />}
              <small>注入分數 {Math.round(chunk.injection_score * 100)}%</small>
              <small>已遮罩 {chunk.pii_masked} 項</small>
            </header>
            <ChunkText content={chunk.content} spans={chunk.spans} />
          </article>
        ))}
      </>}
    </section>
  )
}

export default function Knowledge() {
  const client = useQueryClient()
  const canWrite = useAuthStore((state) => state.user?.role === "admin")
  const [status, setStatus] = useState<DocumentStatus>()
  const [selectedId, setSelectedId] = useState<string | null>(null)
  const [uploadOpen, setUploadOpen] = useState(false)
  const [processing, setProcessing] = useState<KnowledgeDocument[]>([])
  const [confirmation, setConfirmation] = useState<{ action: DocumentAction; document: KnowledgeDocument } | null>(null)
  const query = useDocuments(status)
  const mutation = useDocumentAction()
  const counts = query.data?.pages[0]?.counts
  const pendingIds = new Set(processing.map(({ id }) => id))
  const documents = [
    ...(!status || status === "processing" ? processing : []),
    ...(query.data?.pages.flatMap(({ items }) => items.filter(({ id }) => !pendingIds.has(id))) ?? []),
  ]
  const selectedIndex = documents.findIndex(({ id }) => id === selectedId)
  const previousId = documents[selectedIndex - 1]?.id
  const nextId = documents[selectedIndex + 1]?.id

  useEffect(() => {
    function navigate(event: KeyboardEvent) {
      if (uploadOpen || confirmation || ignoreShortcut(event)) return
      const key = event.key.toLowerCase()
      const id = key === "j" ? nextId : key === "k" ? previousId : undefined
      if (!id) return
      event.preventDefault()
      setSelectedId(id)
    }
    window.addEventListener("keydown", navigate)
    return () => window.removeEventListener("keydown", navigate)
  }, [confirmation, nextId, previousId, uploadOpen])

  const finishPolling = useCallback((id: string) => {
    void client.invalidateQueries({ queryKey: DOCUMENTS_KEY }).then(() => {
      setProcessing((current) => current.filter((doc) => doc.id !== id))
    })
  }, [client])

  function onUploaded(doc: KnowledgeDocument) {
    setUploadOpen(false)
    setStatus(undefined)
    setSelectedId(null)
    if (doc.status === "processing") setProcessing((current) => [doc, ...current])
    void client.invalidateQueries({ queryKey: DOCUMENTS_KEY })
  }

  function runAction() {
    if (!confirmation || mutation.isPending) return
    const { action, document: doc } = confirmation
    mutation.mutate({ id: doc.id, action }, {
      onSuccess: () => {
        setConfirmation(null)
        if (action === "delete") {
          setSelectedId(null)
          setProcessing((current) => current.filter(({ id }) => id !== doc.id))
          client.removeQueries({ queryKey: documentKey(doc.id) })
        }
      },
    })
  }

  return (
    <section className="knowledge-page" aria-labelledby="knowledge-title">
      <PageHeader id="knowledge-title" title="知識庫" actions={canWrite && (
        <button type="button" className="button-primary" onClick={() => setUploadOpen(true)}>上傳文件</button>
      )} />
      <nav className="knowledge-counts" aria-label="依狀態篩選文件">
        {statusOrder.map((state) => (
          <button
            key={state} type="button" className="card knowledge-count" aria-pressed={status === state}
            onClick={() => { setStatus(status === state ? undefined : state); setSelectedId(null) }}
          >
            <span>{statuses[state].label}</span><strong>{counts?.[state] ?? "—"}</strong>
          </button>
        ))}
      </nav>
      <div className={selectedId ? "knowledge-layout knowledge-layout--selected" : "knowledge-layout"}>
        <section className="card flywheel-panel" aria-label="文件列表">
          <div className="knowledge-detail-heading">
            <h2 className="section-title">文件列表</h2>
            <button
              type="button" className="button-secondary" aria-pressed={!status}
              onClick={() => { setStatus(undefined); setSelectedId(null) }}
            >全部狀態</button>
          </div>
          {query.isPending && <p role="status">正在載入文件…</p>}
          {query.isError && <p role="alert">無法載入文件 <button type="button" className="button-secondary" onClick={() => void query.refetch()}>重試</button></p>}
          {query.isSuccess && !documents.length && <p className="flywheel-muted">沒有符合條件的文件。</p>}
          {documents.length > 0 && <>
            <small className="flywheel-muted"><kbd>J</kbd> 下一筆 · <kbd>K</kbd> 上一筆</small>
            <DocumentTable documents={documents} selectedId={selectedId} onSelect={setSelectedId} />
          </>}
          {query.hasNextPage && (
            <button type="button" className="button-secondary knowledge-more" disabled={query.isFetching} onClick={() => void query.fetchNextPage()}>
              {query.isFetchingNextPage ? "載入中…" : "載入更多"}
            </button>
          )}
        </section>
        {selectedId && <DocumentDetails id={selectedId} canWrite={canWrite} onClose={() => setSelectedId(null)} onAction={(action, document) => {
          mutation.reset()
          setConfirmation({ action, document })
        }} />}
      </div>
      {processing.map(({ id }) => <DocumentPoller key={id} id={id} onFinished={finishPolling} />)}
      {canWrite && uploadOpen && <UploadDocumentDialog onCancel={() => setUploadOpen(false)} onUploaded={onUploaded} />}
      {canWrite && confirmation && <ConfirmDialog
        {...confirmations[confirmation.action]}
        description={`「${confirmation.document.title}」${confirmations[confirmation.action].description}`}
        pending={mutation.isPending}
        error={mutation.isError ? "無法更新文件，請確認目前狀態後重試。" : undefined}
        onConfirm={runAction}
        onCancel={() => setConfirmation(null)}
      />}
    </section>
  )
}
