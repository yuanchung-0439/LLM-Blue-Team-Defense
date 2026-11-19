import { Fragment, useState } from "react"
import { Link } from "react-router-dom"

import {
  useConvertToEval, useDeleteGoldenItem, useExportDataset, useGoldenDatasets, useGoldenItems,
  useSealDataset, type GoldenDataset,
} from "@/api/flywheel"
import { RedactedText } from "@/components/chat/RedactedText"
import { storedRedactions } from "@/components/events/guardResults"
import { DatasetLabelBadge } from "@/components/flywheel/DatasetLabelBadge"
import { ConfirmDialog } from "@/components/layout/ConfirmDialog"
import { WriteDatasetMemories } from "@/components/memory/WriteDatasetMemories"
import { useAuthStore } from "@/stores/auth"

export function GoldenDatasets({ query }: { query: ReturnType<typeof useGoldenDatasets> }) {
  return (
    <section className="card flywheel-panel" aria-label="黃金資料集版本">
      {query.isPending && <p role="status">正在載入黃金資料集…</p>}
      {query.isError && <p role="alert">無法載入黃金資料集 <button type="button" onClick={() => void query.refetch()}>重試</button></p>}
      {query.data?.length === 0 && <p>目前沒有黃金資料集</p>}
      {Boolean(query.data?.length) && (
        <div className="flywheel-table-wrap">
          <table className="flywheel-table">
            <thead><tr><th>版本</th><th>狀態</th><th>筆數</th><th>攻擊</th><th>正常</th><th>建立時間</th><th>封版時間</th><th>操作</th></tr></thead>
            <tbody>{query.data?.map((dataset) => <DatasetRows key={dataset.id} dataset={dataset} />)}</tbody>
          </table>
        </div>
      )}
    </section>
  )
}

function DatasetRows({ dataset }: { dataset: GoldenDataset }) {
  const [expanded, setExpanded] = useState(false)
  const [confirming, setConfirming] = useState(false)
  const items = useGoldenItems(dataset.id, expanded)
  const deletion = useDeleteGoldenItem(dataset.id)
  const seal = useSealDataset(dataset.id)
  const sealed = dataset.status === "sealed"

  return (
    <Fragment>
      <tr>
        <th scope="row">v{dataset.version}</th>
        <td>{sealed ? "已封版" : "草稿"}</td>
        <td>{dataset.item_count}</td><td>{dataset.attack_count}</td><td>{dataset.benign_count}</td>
        <td><time dateTime={dataset.created_at}>{new Date(dataset.created_at).toLocaleString("zh-TW")}</time></td>
        <td>{dataset.sealed_at ? <time dateTime={dataset.sealed_at}>{new Date(dataset.sealed_at).toLocaleString("zh-TW")}</time> : "—"}</td>
        <td>
          <div className="flywheel-actions">
            <button type="button" className="button-secondary" aria-expanded={expanded} onClick={() => setExpanded(!expanded)}>
              {expanded ? "收合項目" : "檢視項目"}
            </button>
            {sealed ? <SealedActions dataset={dataset} /> : (
              <button
                type="button" className="button-primary" disabled={deletion.isPending || !dataset.item_count}
                onClick={() => { seal.reset(); setConfirming(true) }}
              >封版</button>
            )}
          </div>
          {confirming && (
            <ConfirmDialog
              title={`封版黃金資料集 v${dataset.version}`}
              description="封版後不可修改，可下載訓練檔或轉為評測資料集。"
              confirmLabel="確認封版"
              pending={seal.isPending}
              error={seal.isError ? "無法封版，請確認草稿包含項目後重試。" : undefined}
              onConfirm={() => seal.mutate(undefined, { onSuccess: () => setConfirming(false) })}
              onCancel={() => setConfirming(false)}
            />
          )}
        </td>
      </tr>
      {expanded && (
        <tr>
          <td colSpan={8}>
            {items.isPending && <p role="status">正在載入資料集項目…</p>}
            {items.isError && <p role="alert">無法載入資料集項目 <button type="button" onClick={() => void items.refetch()}>重試</button></p>}
            {deletion.isError && <p role="alert">無法刪除資料集項目，請重試。</p>}
            {items.data?.length === 0 && <p>沒有資料集項目</p>}
            {Boolean(items.data?.length) && (
              <ul className="flywheel-items" aria-label={`v${dataset.version} 項目`}>
                {items.data?.map((item) => (
                  <li key={item.id}>
                    <dl className="flywheel-details">
                      <dt>問題</dt><dd><RedactedText text={item.question} findings={storedRedactions(item.question)} /></dd>
                      <dt>回答</dt><dd><RedactedText text={item.answer} findings={storedRedactions(item.answer)} /></dd>
                      <dt>標籤</dt><dd><DatasetLabelBadge label={item.label} /></dd>
                    </dl>
                    {!sealed && (
                      <button
                        type="button" className="button-secondary" disabled={deletion.isPending || seal.isPending}
                        onClick={() => deletion.mutate(item.id)}
                      >刪除項目</button>
                    )}
                  </li>
                ))}
              </ul>
            )}
          </td>
        </tr>
      )}
    </Fragment>
  )
}

function SealedActions({ dataset }: { dataset: GoldenDataset }) {
  const download = useExportDataset(dataset)
  const convert = useConvertToEval(dataset.id)
  const isAdmin = useAuthStore((state) => state.user?.role === "admin")
  return (
    <>
      {(["chat", "classifier"] as const).map((format) => (
        <button
          type="button" className="button-secondary" key={format} disabled={download.isPending}
          onClick={() => download.mutate(format)}
        >下載 JSONL（{format}）</button>
      ))}
      {download.isError && <p role="alert">無法下載訓練檔，請重試。</p>}
      <button type="button" className="button-secondary" disabled={convert.isPending} onClick={() => convert.mutate()}>
        轉為評測資料集
      </button>
      {convert.isError && <p role="alert">無法轉為評測資料集，請重試。</p>}
      {convert.data && (
        <Link to={`/eval?${new URLSearchParams({ dataset: convert.data.eval_dataset_id })}`}>
          前往評測中心（{convert.data.samples} 筆）
        </Link>
      )}
      {isAdmin && <WriteDatasetMemories id={dataset.id} />}
    </>
  )
}
