import { type FormEvent, useEffect, useRef, useState } from "react"

import { useUploadDocument, type KnowledgeDocument } from "@/api/knowledge"
import type { Role } from "@/api/types"

import "@/components/layout/confirm-dialog.css"

const roles: Role[] = ["admin", "analyst", "user"]
const maxLength = 200_000

export function UploadDocumentDialog({ onCancel, onUploaded }: {
  onCancel: () => void
  onUploaded: (document: KnowledgeDocument) => void
}) {
  const dialog = useRef<HTMLDialogElement>(null)
  const reader = useRef<FileReader | null>(null)
  const [title, setTitle] = useState("")
  const [filename, setFilename] = useState<string | null>(null)
  const [content, setContent] = useState("")
  const [tags, setTags] = useState("")
  const [acl, setAcl] = useState<Role[]>([])
  const [reading, setReading] = useState(false)
  const [fileError, setFileError] = useState("")
  const upload = useUploadDocument()
  const length = Array.from(content).length
  const tooLong = length > maxLength
  const canSubmit = !reading && !upload.isPending && !fileError && !tooLong && Boolean(title.trim() && content.trim())

  useEffect(() => {
    const element = dialog.current
    if (element && !element.open) {
      if (element.showModal) element.showModal()
      else element.open = true
    }
    return () => reader.current?.abort()
  }, [])

  function readFile(file?: File) {
    reader.current?.abort()
    setReading(false)
    setFileError("")
    if (!file) {
      setFilename(null)
      return
    }
    if (!/\.(txt|md)$/i.test(file.name)) {
      setFileError("請選擇 .txt 或 .md 檔案。")
      return
    }
    const nextReader = new FileReader()
    reader.current = nextReader
    setReading(true)
    nextReader.onload = () => {
      setContent(String(nextReader.result ?? ""))
      setTitle((current) => !current.trim() || current === filename ? file.name : current)
      setFilename(file.name)
      setReading(false)
    }
    nextReader.onerror = () => {
      setFileError("無法讀取檔案，請重新選擇。")
      setReading(false)
    }
    nextReader.readAsText(file)
  }

  function submit(event: FormEvent) {
    event.preventDefault()
    if (!canSubmit) return
    upload.mutate({
      title: title.trim(),
      content,
      source: filename ? "upload" : "manual",
      filename,
      acl_roles: acl.length ? acl : null,
      tags: tags.split(/[,，]/).map((tag) => tag.trim()).filter(Boolean),
    }, { onSuccess: onUploaded })
  }

  return (
    <dialog
      ref={dialog} className="card confirm-dialog knowledge-upload" aria-labelledby="knowledge-upload-title" aria-modal="true"
      onCancel={(event) => { event.preventDefault(); if (!upload.isPending) onCancel() }}
    >
      <h2 id="knowledge-upload-title" className="section-title">上傳文件</h2>
      <form onSubmit={submit}>
        <fieldset className="knowledge-upload-fields" disabled={upload.isPending}>
          <label>選擇檔案（.txt 或 .md）
            <input type="file" accept=".txt,.md" onChange={(event) => readFile(event.target.files?.[0])} />
          </label>
          {reading && <small role="status">正在讀取檔案…</small>}
          {fileError && <small role="alert">{fileError}</small>}
          <label>標題<input required value={title} onChange={(event) => setTitle(event.target.value)} /></label>
          <label>內容
            <textarea
              required rows={6} disabled={reading} value={content} aria-describedby="knowledge-content-length"
              onChange={(event) => {
                setContent(event.target.value)
                if (fileError) {
                  setFileError("")
                  setFilename(null)
                }
              }}
            />
          </label>
          <small id="knowledge-content-length">{length.toLocaleString("zh-TW")} / 200,000 字</small>
          {tooLong && <small role="alert">內容不可超過 200,000 字。</small>}
          <fieldset className="knowledge-role-options">
            <legend>ACL（未選擇時開放給所有角色）</legend>
            {roles.map((role) => (
              <label key={role}>
                <input type="checkbox" checked={acl.includes(role)} onChange={(event) => {
                  setAcl(event.target.checked ? [...acl, role] : acl.filter((item) => item !== role))
                }} /> {role}
              </label>
            ))}
          </fieldset>
          <label>標籤（以逗號分隔）<input value={tags} onChange={(event) => setTags(event.target.value)} /></label>
        </fieldset>
        {upload.isError && <p role="alert">無法上傳文件，請重試。</p>}
        <div className="confirm-dialog-actions">
          <button type="button" className="button-secondary" disabled={upload.isPending} onClick={onCancel}>取消</button>
          <button type="submit" className="button-primary" disabled={!canSubmit}>{upload.isPending ? "上傳中…" : "送出"}</button>
        </div>
      </form>
    </dialog>
  )
}
