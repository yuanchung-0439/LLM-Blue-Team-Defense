import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it } from "vitest"

import { InvisibleCharView } from "@/components/pipeline/InvisibleCharView"

describe("InvisibleCharView", () => {
  afterEach(cleanup)

  it("把零寬與 Unicode Tag 字元顯示為碼位標記", () => {
    render(<InvisibleCharView text={`前\u200B中\u200E${String.fromCodePoint(0xe0061)}後`} />)

    expect(screen.getByText("U+200B")).toBeInTheDocument()
    expect(screen.getByText("U+200E")).toBeInTheDocument()
    expect(screen.getByText("U+E0061")).toBeInTheDocument()
    expect(screen.getByLabelText("不可見字元 U+200B")).toHaveStyle({ color: "var(--decision-block)" })
  })

  it("一般文字保持可讀且不產生標記", () => {
    render(<InvisibleCharView text="一般文字" />)

    expect(screen.getByText("一般文字")).toBeInTheDocument()
    expect(screen.queryByText(/^U\+/)).not.toBeInTheDocument()
  })
})
