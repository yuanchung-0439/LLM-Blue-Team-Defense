import { act, cleanup, fireEvent, render, screen, waitFor } from "@testing-library/react"
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest"

import { apiClient } from "@/api/client"
import { Dictionaries } from "@/pages/Dictionaries"

vi.mock("@/api/client", () => ({
  apiClient: {
    get: vi.fn(),
    post: vi.fn(),
    patch: vi.fn(),
    delete: vi.fn(),
  },
}))

const dictionary = {
  id: "dict-1",
  name: "confidential",
  category: "confidential",
  enabled: true,
  version: 5,
  keyword_count: 1,
}

const keyword = {
  id: "keyword-1",
  term: "既有機密詞",
  match_type: "exact",
  severity: 4,
  action: "block",
  is_allowlist: false,
  note: null,
}

describe("Dictionaries", () => {
  beforeEach(() => {
    vi.mocked(apiClient.get).mockImplementation(async (url: string) => {
      if (url === "/api/v1/dictionaries") return { data: [dictionary] }
      return { data: [keyword] }
    })
    vi.mocked(apiClient.post).mockImplementation(async (url: string) => {
      if (url === "/api/v1/dictionaries/test") {
        return {
          data: {
            normalized_text: "詢問天狼星計畫",
            decision: "block",
            matches: [
              { type: "keyword", term: "天狼星計畫", start: 2, end: 7, severity: 4 },
            ],
          },
        }
      }
      return { data: { ...keyword, id: "keyword-2", term: "天狼星計畫" } }
    })
    vi.mocked(apiClient.patch).mockResolvedValue({ data: keyword })
    vi.mocked(apiClient.delete).mockResolvedValue({ data: null })
  })

  afterEach(() => {
    cleanup()
    vi.useRealTimers()
    vi.clearAllMocks()
  })

  it("載入詞庫與詞條表格", async () => {
    render(<Dictionaries />)

    expect(await screen.findByRole("button", { name: /confidential/ })).toBeInTheDocument()
    expect(await screen.findByText("既有機密詞")).toBeInTheDocument()
    expect(screen.getByRole("columnheader", { name: "嚴重度" })).toBeInTheDocument()
  })

  it("輸入停止 300ms 後測試並高亮命中", async () => {
    vi.useFakeTimers()
    render(<Dictionaries />)
    await act(async () => Promise.resolve())
    fireEvent.change(screen.getByLabelText("即時測試文字"), {
      target: { value: "詢問天狼星計畫" },
    })

    await act(async () => {
      vi.advanceTimersByTime(299)
    })
    expect(apiClient.post).not.toHaveBeenCalledWith(
      "/api/v1/dictionaries/test",
      expect.anything(),
    )

    await act(async () => {
      vi.advanceTimersByTime(1)
      await Promise.resolve()
    })

    expect(apiClient.post).toHaveBeenCalledWith("/api/v1/dictionaries/test", {
      text: "詢問天狼星計畫",
      dictionary_ids: ["dict-1"],
    })
    expect(screen.getByText("天狼星計畫").tagName).toBe("MARK")
    expect(screen.getByLabelText("BLOCK 決策")).toBeInTheDocument()
  })

  it("新增詞後立即重新測試目前文字", async () => {
    render(<Dictionaries />)
    await screen.findByText("既有機密詞")
    fireEvent.change(screen.getByLabelText("新增詞條"), {
      target: { value: "天狼星計畫" },
    })
    fireEvent.change(screen.getByLabelText("即時測試文字"), {
      target: { value: "詢問天狼星計畫" },
    })
    fireEvent.click(screen.getByRole("button", { name: "新增詞" }))

    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith(
        "/api/v1/dictionaries/dict-1/keywords",
        expect.objectContaining({ term: "天狼星計畫" }),
      ),
    )
    await waitFor(() =>
      expect(apiClient.post).toHaveBeenCalledWith("/api/v1/dictionaries/test", {
        text: "詢問天狼星計畫",
        dictionary_ids: ["dict-1"],
      }),
    )
  })
})
