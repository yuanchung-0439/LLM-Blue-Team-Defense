import { useEffect, useRef } from "react"

import "./confirm-dialog.css"

interface ConfirmDialogProps {
  title: string
  description: string
  confirmLabel: string
  pending: boolean
  error?: string
  onConfirm: () => void
  onCancel: () => void
}

export function ConfirmDialog({ title, description, confirmLabel, pending, error, onConfirm, onCancel }: ConfirmDialogProps) {
  const dialog = useRef<HTMLDialogElement>(null)
  const cancel = useRef<HTMLButtonElement>(null)

  useEffect(() => {
    const element = dialog.current
    if (!element || element.open) return
    if (element.showModal) element.showModal()
    else element.open = true
    cancel.current?.focus()
  }, [])

  return (
    <dialog
      ref={dialog} className="card confirm-dialog" aria-label={title} aria-modal="true"
      onCancel={(event) => { event.preventDefault(); if (!pending) onCancel() }}
    >
      <h2 className="section-title">{title}</h2>
      <p>{description}</p>
      {error && <p role="alert">{error}</p>}
      <div className="confirm-dialog-actions">
        <button ref={cancel} type="button" className="button-secondary" disabled={pending} onClick={onCancel}>取消</button>
        <button type="button" className="button-primary" disabled={pending} onClick={onConfirm}>{confirmLabel}</button>
      </div>
    </dialog>
  )
}
