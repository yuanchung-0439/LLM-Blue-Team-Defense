import { useState } from "react"

import type { FieldSpec, JsonValue } from "@/components/policy/schema"

interface FieldInputProps {
  guard: string
  spec: FieldSpec
  value: JsonValue | undefined
  onChange: (value: JsonValue | undefined) => void
}

/** 依 FieldSpec 渲染單一設定欄位；`undefined` 表示「使用 Guard 預設值」（從設定中移除）。 */
export function FieldInput({ guard, spec, value, onChange }: FieldInputProps) {
  const id = `${guard}.${spec.key}`
  const effective = value === undefined ? spec.default : value
  const isNull = effective === null

  const label = (
    <label htmlFor={id} className="policy-field__label">
      {spec.label}
      {value === undefined ? <small>（預設）</small> : null}
    </label>
  )

  if (spec.kind === "toggle") {
    return (
      <div className="policy-field">
        {label}
        <input id={id} type="checkbox" role="switch" checked={Boolean(effective)}
               onChange={(e) => onChange(e.target.checked)} />
      </div>
    )
  }

  if (spec.kind === "select") {
    return (
      <div className="policy-field">
        {label}
        <select id={id} value={effective == null ? "" : String(effective)}
                onChange={(e) => onChange(e.target.value === "" ? (spec.nullable ? null : undefined)
                  : e.target.value)}>
          {spec.nullable || spec.default === undefined ? <option value="">（預設 / 不指定）</option> : null}
          {spec.options?.map((o) => <option key={o} value={o}>{o}</option>)}
        </select>
      </div>
    )
  }

  if (spec.kind === "slider" || spec.kind === "number") {
    const num = typeof effective === "number" ? effective : (spec.min ?? 0)
    return (
      <div className="policy-field">
        {label}
        <div className="policy-field__control">
          {spec.nullable ? (
            <label className="policy-field__nullable">
              <input type="checkbox" checked={!isNull} aria-label={`${spec.label} 啟用`}
                     onChange={(e) => onChange(e.target.checked ? num : null)} />
              使用
            </label>
          ) : null}
          {spec.kind === "slider" ? (
            <>
              <input id={id} type="range" min={spec.min} max={spec.max} step={spec.step}
                     value={num} disabled={isNull}
                     onChange={(e) => onChange(Number(e.target.value))} />
              <output htmlFor={id}>{isNull ? "停用" : num.toFixed(2)}</output>
            </>
          ) : (
            <input id={id} type="number" min={spec.min} max={spec.max} step={spec.step}
                   value={isNull ? "" : num} disabled={isNull}
                   onChange={(e) => {
                     if (e.target.value === "") return onChange(undefined)
                     const n = Number(e.target.value)
                     onChange(spec.integer ? Math.round(n) : n)
                   }} />
          )}
        </div>
      </div>
    )
  }

  if (spec.kind === "list") {
    const items = Array.isArray(effective) ? effective.map(String) : []
    return (
      <div className="policy-field">
        {label}
        <input id={id} type="text" value={items.join(", ")} placeholder="以逗號分隔"
               onChange={(e) => onChange(
                 e.target.value.split(",").map((s) => s.trim()).filter(Boolean))} />
      </div>
    )
  }

  if (spec.kind === "json") return <JsonField id={id} label={label} value={effective}
                                              onChange={onChange} />

  return (
    <div className="policy-field">
      {label}
      <input id={id} type="text" value={effective == null ? "" : String(effective)}
             onChange={(e) => onChange(e.target.value === "" ? undefined : e.target.value)} />
    </div>
  )
}

function JsonField({ id, label, value, onChange }: {
  id: string; label: JSX.Element; value: JsonValue | undefined
  onChange: (value: JsonValue | undefined) => void
}) {
  const [text, setText] = useState(JSON.stringify(value ?? {}))
  const [error, setError] = useState("")
  return (
    <div className="policy-field policy-field--wide">
      {label}
      <input id={id} type="text" value={text} aria-invalid={Boolean(error)}
             onChange={(e) => {
               setText(e.target.value)
               try {
                 onChange(JSON.parse(e.target.value) as JsonValue)
                 setError("")
               } catch {
                 setError("JSON 格式錯誤")
               }
             }} />
      {error ? <small role="alert" className="policy-field__error">{error}</small> : null}
    </div>
  )
}
