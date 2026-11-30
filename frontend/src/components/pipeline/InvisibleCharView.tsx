import type { CSSProperties } from "react"

interface InvisibleCharViewProps {
  text: string
}

const markerStyle: CSSProperties = {
  display: "inline-block",
  margin: "0 .12rem",
  padding: ".05rem .3rem",
  border: "1px solid var(--decision-block)",
  borderRadius: ".25rem",
  color: "var(--decision-block)",
  background: "var(--decision-block-bg)",
  fontSize: ".78em",
  fontWeight: 800,
}

function invisibleCodePoint(codePoint: number): boolean {
  return (
    (codePoint >= 0x200b && codePoint <= 0x200f) ||
    codePoint === 0x2060 ||
    codePoint === 0xfeff ||
    (codePoint >= 0xe0000 && codePoint <= 0xe007f)
  )
}

export function InvisibleCharView({ text }: InvisibleCharViewProps) {
  return (
    <span style={{ whiteSpace: "pre-wrap", overflowWrap: "anywhere" }}>
      {Array.from(text).map((character, index) => {
        const codePoint = character.codePointAt(0) ?? 0
        if (!invisibleCodePoint(codePoint)) return character
        const label = `U+${codePoint.toString(16).toUpperCase().padStart(4, "0")}`
        return (
          <mark
            key={`${index}-${label}`}
            aria-label={`不可見字元 ${label}`}
            title={`不可見字元 ${label}`}
            style={markerStyle}
          >
            {label}
          </mark>
        )
      })}
    </span>
  )
}
