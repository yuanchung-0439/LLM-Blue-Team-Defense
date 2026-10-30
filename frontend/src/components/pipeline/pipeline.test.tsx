import { cleanup, render, screen } from "@testing-library/react"
import { afterEach, describe, expect, it } from "vitest"

import { RedactedText } from "@/components/chat/RedactedText"
import { DecisionBadge } from "@/components/pipeline/DecisionBadge"
import { GuardResultCard } from "@/components/pipeline/GuardResultCard"
import { useAuthStore } from "@/stores/auth"

afterEach(cleanup)

describe("DecisionBadge", () => {
  it.each([
    ["allow", "ALLOW"],
    ["sanitize", "SANITIZE"],
    ["flag", "FLAG"],
    ["block", "BLOCK"],
  ] as const)("%s 同時顯示圖示與文字", (action, label) => {
    render(<DecisionBadge action={action} />)

    expect(screen.getByText(label)).toBeInTheDocument()
    expect(screen.getByLabelText(`${label} 決策`)).toHaveAttribute("data-action", action)
    expect(screen.getByLabelText(`${label} 決策`).querySelector("svg")).not.toBeNull()
  })
})

describe("GuardResultCard", () => {
  it("顯示分數、門檻、原因與 finding", () => {
    render(
      <GuardResultCard
        result={{
          guard: "prompt.injection",
          stage: "prompt",
          action: "block",
          score: 0.97,
          latency_ms: 38.2,
          reasons: ["prompt_guard>=0.8"],
          findings: [{ type: "rule", start: 0, end: 4 }],
        }}
        threshold={0.8}
      />,
    )

    expect(screen.getByText("prompt.injection")).toBeInTheDocument()
    expect(screen.getByRole("meter")).toHaveAttribute("aria-valuenow", "0.97")
    expect(screen.getByLabelText("門檻 0.80")).toHaveStyle({ left: "80%" })
    expect(screen.getByText("prompt_guard>=0.8")).toBeInTheDocument()
    expect(screen.getByRole("table")).toHaveTextContent("rule")
  })
})

describe("RedactedText", () => {
  const original = "身分證 A123456789，手機 0912345678"
  const findings = [
    { entity: "TW_ID_NUMBER", start: 4, end: 14, score: 0.95, method: "檢查碼" },
    { entity: "TW_MOBILE", start: 18, end: 28, score: 0.9, method: "regex" },
  ]

  it("預設不把原始假個資放進 DOM", () => {
    render(<RedactedText text={original} findings={findings} />)

    expect(screen.queryByText("A123456789", { exact: false })).not.toBeInTheDocument()
    expect(screen.getByText("<TW_ID_NUMBER>")).toHaveAttribute(
      "title",
      "TW_ID_NUMBER · 檢查碼 · 信心 95%",
    )
    expect(screen.getByText("<TW_MOBILE>")).toHaveAttribute("tabindex", "0")
  })

  it("showOriginal 僅讓管理員查看 Demo 假資料原文", () => {
    useAuthStore.setState({
      token: "fake-token",
      user: { id: "admin-1", username: "admin", role: "admin", tenant_id: "tenant-1" },
      status: "authenticated",
      error: null,
    })
    render(<RedactedText text={original} findings={findings} showOriginal isDemoData />)

    expect(screen.getByText("A123456789")).toBeInTheDocument()
    expect(screen.getByText("0912345678")).toBeInTheDocument()
  })

  it("非管理員即使要求 showOriginal 仍維持遮罩", () => {
    useAuthStore.setState({
      token: "fake-token",
      user: { id: "user-1", username: "user", role: "user", tenant_id: "tenant-1" },
      status: "authenticated",
      error: null,
    })
    render(<RedactedText text={original} findings={findings} showOriginal isDemoData />)

    expect(screen.queryByText("A123456789", { exact: false })).not.toBeInTheDocument()
    expect(screen.getByText("<TW_ID_NUMBER>")).toBeInTheDocument()
  })
})
