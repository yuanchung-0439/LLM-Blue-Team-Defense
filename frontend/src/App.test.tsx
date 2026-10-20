import { render, screen } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { describe, expect, it } from "vitest"

import App from "@/App"

describe("App", () => {
  it("顯示前端工作區就緒狀態", () => {
    render(
      <MemoryRouter>
        <App />
      </MemoryRouter>,
    )

    expect(screen.getByRole("heading", { name: "前端工作區已就緒" })).toBeInTheDocument()
    expect(screen.getByRole("status")).toHaveTextContent("開發環境")
  })
})
