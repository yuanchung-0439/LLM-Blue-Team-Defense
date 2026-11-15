import type { ReviewMode } from "@/api/types"
import { reviewThreshold, type GuardSchemaItem, type ReviewPolicy } from "@/components/policy/schema"

const MODERATION_CATEGORIES = Array.from({ length: 14 }, (_, index) => `S${index + 1}`)

export function ReviewFields({ value, guards, onChange }: {
  value: ReviewPolicy
  guards: GuardSchemaItem[]
  onChange: (value: ReviewPolicy) => void
}) {
  const guardOptions = [...new Set([...guards.map(({ name }) => name), ...value.high_guards])]
  const categoryOptions = [...new Set([...MODERATION_CATEGORIES, ...value.low_moderation_categories])]
  return (
    <section className="card policy-block" aria-labelledby="policy-review-title">
      <h2 id="policy-review-title" className="section-title">人工審查</h2>
      <div className="policy-review-fields">
        <label className="policy-field policy-field__label">
          啟用人工審查
          <input type="checkbox" role="switch" checked={value.enabled}
                 onChange={(event) => onChange({ ...value, enabled: event.target.checked })} />
        </label>
        <ReviewModeField label="中風險處置" value={value.medium_mode}
                         onChange={(medium_mode) => onChange({ ...value, medium_mode })} />
        <ReviewModeField label="高風險處置" value={value.high_mode}
                         onChange={(high_mode) => onChange({ ...value, high_mode })} />
        <ThresholdField id="review-high-score" label="高風險分數門檻" value={value.high_score}
                        onChange={(high_score) => onChange({ ...value, high_score })} />
        <label className="policy-field policy-field__label">
          允許沿用審查結果
          <input type="checkbox" role="switch" checked={value.reuse.enabled}
                 onChange={(event) => onChange({ ...value, reuse: { ...value.reuse, enabled: event.target.checked } })} />
        </label>
        <ThresholdField id="review-similarity" label="相似度門檻" value={value.reuse.similarity}
                        onChange={(similarity) => onChange({ ...value, reuse: { ...value.reuse, similarity } })} />
        <ReviewChoices label="高風險 Guards" options={guardOptions} selected={value.high_guards}
                       onChange={(high_guards) => onChange({ ...value, high_guards })} />
        <ReviewChoices label="低風險內容安全類別" options={categoryOptions} selected={value.low_moderation_categories}
                       onChange={(low_moderation_categories) => onChange({ ...value, low_moderation_categories })} />
      </div>
    </section>
  )
}

function ReviewModeField({ label, value, onChange }: {
  label: string; value: ReviewMode; onChange: (value: ReviewMode) => void
}) {
  return (
    <label className="policy-field policy-field__label">
      {label}
      <select value={value} onChange={(event) => onChange(event.target.value === "hold" ? "hold" : "post")}>
        <option value="post">事後審</option>
        <option value="hold">事前審</option>
      </select>
    </label>
  )
}

function ThresholdField({ id, label, value, onChange }: {
  id: string; label: string; value: number; onChange: (value: number) => void
}) {
  const valid = reviewThreshold.safeParse(value).success
  return (
    <div className="policy-field">
      <label htmlFor={id} className="policy-field__label">{label}</label>
      <input id={id} type="number" min={0} max={1} step="any" value={Number.isFinite(value) ? value : ""}
             aria-invalid={!valid} aria-describedby={valid ? undefined : `${id}-error`}
             onChange={(event) => onChange(event.target.valueAsNumber)} />
      {!valid && <small id={`${id}-error`} className="policy-field__error" role="alert">請輸入 0 到 1 之間的數值</small>}
    </div>
  )
}

function ReviewChoices({ label, options, selected, onChange }: {
  label: string; options: string[]; selected: string[]; onChange: (value: string[]) => void
}) {
  return (
    <fieldset className="policy-review-choices policy-field--wide">
      <legend className="policy-field__label">{label}</legend>
      {options.map((option) => (
        <label key={option}>
          <input type="checkbox" checked={selected.includes(option)} onChange={(event) =>
            onChange(event.target.checked ? [...selected, option] : selected.filter((item) => item !== option))} />
          {option}
        </label>
      ))}
    </fieldset>
  )
}
