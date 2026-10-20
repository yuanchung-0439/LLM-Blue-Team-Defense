"""GuardContext：一次請求在 Pipeline 中流動的狀態（已凍結）。

規格見 docs/01 §3.3。`build_context()` 與 `final_messages()` 在建立 context 時使用。

⚠ 本檔中的 `GuardContext` 欄位屬於凍結介面：修改需要 A、B、C 三人同意。
"""

from __future__ import annotations

import inspect
from collections.abc import Awaitable, Callable
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.guards.base import GuardResult, Stage

__all__ = ["EmitHook", "GuardContext", "TextRevision"]

EmitHook = Callable[[GuardResult], Awaitable[None] | None]
"""每產生一筆 GuardResult 就呼叫一次；演練台 SSE 用（可為同步或非同步函式）。"""


class TextRevision(BaseModel):
    """`current_text` 的一次改寫紀錄（只存在記憶體，不寫入資料庫）。"""

    stage: Stage
    guard: str | None = None
    text: str


class GuardContext(BaseModel):
    """一次請求的完整上下文，所有 Guard 共用同一個實例。

    文字追蹤：
    - `original_text`：使用者這一輪的原始輸入，建立後不再變動。
    - `current_text`：目前最新的文字；各層 SANITIZE 後由 Pipeline 呼叫
      `set_current_text()` 更新，下一層 Guard 讀到的就是改寫後的版本。
    - `normalized_text`：Input 層處理後的文字（Input 層沒改寫時等於原文）。

    隱私：本物件只存在於單次請求的記憶體中；寫入資料庫時只存遮罩後文字與 SHA-256。
    """

    model_config = ConfigDict(arbitrary_types_allowed=True)

    request_id: str
    tenant_id: str
    """不同應用 / 部門可套不同策略。"""
    user_id: str
    session_id: str | None = None
    messages: list[dict[str, Any]]
    """原始 OpenAI 格式 messages。"""
    original_text: str
    system_prompt: str = ""
    retrieved_docs: list[dict[str, Any]] = Field(default_factory=list)
    tool_calls: list[dict[str, Any]] = Field(default_factory=list)
    llm_output: str | None = None
    canary_token: str | None = None
    policy: Any = None
    """本次請求生效的策略快照（版本凍結）；型別為 `PolicySnapshot`。"""
    results: list[GuardResult] = Field(default_factory=list)
    """依執行順序排列的 GuardResult；由 Pipeline 加入並填 `seq`。"""
    usage: dict[str, Any] | None = None
    """LLM 回傳的 token 用量（prompt_tokens、completion_tokens、total_tokens）。"""
    revisions: list[TextRevision] = Field(default_factory=list)
    """`current_text` 的改寫歷程，供演練台顯示正規化 diff。"""
    emit_hook: EmitHook | None = Field(default=None, exclude=True, repr=False)

    @property
    def current_text(self) -> str:
        return self.revisions[-1].text if self.revisions else self.original_text

    @property
    def normalized_text(self) -> str:
        for rev in reversed(self.revisions):
            if rev.stage is Stage.INPUT:
                return rev.text
        return self.original_text

    def set_current_text(self, stage: Stage, text: str, guard: str | None = None) -> None:
        """由 Pipeline 在某 Guard 回傳 `modified_text` 後呼叫；內容沒變時不記錄。"""
        if text != self.current_text:
            self.revisions.append(TextRevision(stage=stage, guard=guard, text=text))

    async def emit(self, result: GuardResult) -> None:
        """把結果推給訂閱者（例如演練台 SSE）；沒有訂閱者時為 no-op。"""
        if self.emit_hook is None:
            return
        ret = self.emit_hook(result)
        if inspect.isawaitable(ret):
            await ret
