import { render, screen } from "@testing-library/react"
import { describe, expect, it } from "vitest"

import { LiveToast, type LiveToastItem } from "@/components/LiveToast"

const items: LiveToastItem[] = [
  { id: "1", decision: "allow", title: "已允許", message: "第一筆" },
  { id: "2", decision: "sanitize", title: "已遮罩", message: "第二筆" },
  { id: "3", decision: "flag", title: "待審查", message: "第三筆" },
  { id: "4", decision: "block", title: "已阻擋", message: "第四筆" },
]

describe("LiveToast", () => {
  it("只顯示最新三則且每則包含決策文字", () => {
    render(<LiveToast items={items} />)

    expect(screen.queryByText("第一筆")).not.toBeInTheDocument()
    expect(screen.getByText("第二筆")).toBeInTheDocument()
    expect(screen.getByText("第三筆")).toBeInTheDocument()
    expect(screen.getByText("第四筆")).toBeInTheDocument()
    expect(screen.getByText("SANITIZE")).toBeInTheDocument()
    expect(screen.getByText("FLAG")).toBeInTheDocument()
    expect(screen.getByText("BLOCK")).toBeInTheDocument()
  })
})
