import { cleanup, render, screen, within } from "@testing-library/react"
import { MemoryRouter } from "react-router-dom"
import { afterEach, expect, it } from "vitest"

import Login from "@/pages/Login"

afterEach(cleanup)

it("登入頁以雙行主標呈現品牌並保留登入表單標題", () => {
  render(<MemoryRouter><Login /></MemoryRouter>)

  const title = screen.getByRole("heading", { level: 1, name: "LLM 藍隊防禦" })
  expect(within(title).getByText("LLM")).toBeInTheDocument()
  expect(within(title).getByText("藍隊防禦")).toBeInTheDocument()
  expect(screen.getByRole("heading", { level: 2, name: "登入" })).toBeInTheDocument()
})
