"""Defense Pipeline 執行器。

規則（docs/01 §3.2）：
1. 依層執行；同層互不相依的 Guard 以 `asyncio.gather` 平行執行。
2. SANITIZE 的 `modified_text` 依 Guard 註冊順序套用到 `ctx.current_text`，下一層讀到改寫後文字；
   Output 層則套用到 `ctx.llm_output`。
3. 任一層出現 BLOCK 且策略 `fail_fast` → 立即短路，後續層不執行（也不呼叫 LLM）。
4. Guard 例外或逾時 → 依 `on_error`（fail_open / fail_closed）轉成 ALLOW / BLOCK，
   原因記為 `guard_error:<型別>`。記憶層失敗時略過，主對話繼續。
5. 每個 Guard 有獨立 timeout（設定 `timeout`，預設 2 秒）。
6. 每筆結果依序填入 `seq`、加入 `ctx.results`，並呼叫 `ctx.emit()`（演練台 SSE）。

`input.normalize` 必須先於其他 Input Guard 執行（其餘 Guard 才看得到正規化後的文字），
因此列在 `LEADING_GUARDS`，會在同層其他 Guard 之前單獨執行。
`output.format` 先清理模型回答，其他輸出 Guard 才檢查清理後的文字
（同一批平行執行的改寫會互相覆蓋）。
`memory.recall` 同樣先於 `memory.write` 執行，避免召回本輪剛寫入的記憶。
"""

from __future__ import annotations

import asyncio
import time
from collections.abc import Mapping, Sequence
from typing import Any, Literal, Protocol

from app.guards.base import Action, BaseGuard, GuardResult, Stage
from app.pipeline.context import GuardContext
from app.pipeline.decision import Decision, aggregate

__all__ = [
    "DEFAULT_TIMEOUT",
    "INPUT_STAGES",
    "LEADING_GUARDS",
    "OUTPUT_STAGES",
    "Pipeline",
    "PipelinePolicy",
]

INPUT_STAGES: tuple[Stage, ...] = (Stage.INPUT, Stage.DLP, Stage.PROMPT)
OUTPUT_STAGES: tuple[Stage, ...] = (Stage.OUTPUT, Stage.RUNTIME)
"""⑧ Runtime 在取得 LLM 回應與 usage 後執行（每日 token 預算）。"""
LEADING_GUARDS: frozenset[str] = frozenset({"input.normalize", "output.format", "memory.recall"})
DEFAULT_TIMEOUT = 2.0


class PipelinePolicy(Protocol):
    """Pipeline 對策略快照的最小需求；正式型別為 `PolicySnapshot`。"""

    @property
    def fail_fast(self) -> bool: ...

    @property
    def on_error(self) -> Literal["fail_open", "fail_closed"]: ...

    def enabled(self, guard_name: str) -> bool: ...

    def cfg(self, guard_name: str) -> dict[str, Any]: ...


class Pipeline:
    def __init__(self, guards: Mapping[Stage, Sequence[BaseGuard]], policy: PipelinePolicy) -> None:
        self.guards = guards
        self.policy = policy

    async def run_input(self, ctx: GuardContext) -> Decision:
        """① Input → ② DLP → ③ Prompt。"""
        return await self._run(INPUT_STAGES, ctx)

    async def run_output(self, ctx: GuardContext) -> Decision:
        """⑥ Output → ⑧ Runtime。"""
        return await self._run(OUTPUT_STAGES, ctx)

    async def _run(self, stages: Sequence[Stage], ctx: GuardContext) -> Decision:
        start = len(ctx.results)
        for i, stage in enumerate(stages):
            worst = await self.run_stage(stage, ctx)
            if worst is Action.BLOCK and self.policy.fail_fast:
                return aggregate(ctx.results[start:], skipped=stages[i + 1 :])
        return aggregate(ctx.results[start:])

    async def run_stage(self, stage: Stage, ctx: GuardContext) -> Action:
        """執行單一層，回傳該層最嚴重的動作。"""
        enabled = [g for g in self.guards.get(stage, ()) if self.policy.enabled(g.name)]
        leading = [g for g in enabled if g.name in LEADING_GUARDS]
        citation = [g for g in enabled if g.name == "output.citation"]
        rest = [g for g in enabled if g.name not in LEADING_GUARDS and g not in citation]

        actions: list[Action] = []
        for g in leading:  # 依序執行，讓後面的 Guard 讀到正規化後文字
            actions += await self._run_batch(stage, [g], ctx)
            if actions[-1] is Action.BLOCK and self.policy.fail_fast:
                return Action.BLOCK
        if rest:
            actions += await self._run_batch(stage, rest, ctx)
        if citation and Action.BLOCK not in actions:
            # 引用檢查須讀取其他輸出 Guard 已改寫的回覆。
            actions += await self._run_batch(stage, citation, ctx)
        return Action.worst(*actions)

    async def _run_batch(
        self, stage: Stage, guards: Sequence[BaseGuard], ctx: GuardContext
    ) -> list[Action]:
        results = await asyncio.gather(*(self._run_one(g, ctx) for g in guards))
        for r in results:  # 依註冊順序記錄與套用，結果可重現
            r.seq = len(ctx.results)
            ctx.results.append(r)
            if r.modified_text is not None:
                if stage is Stage.OUTPUT:  # 輸出層改寫的是模型回應（例如個資遮罩）
                    ctx.llm_output = r.modified_text
                else:
                    ctx.set_current_text(stage, r.modified_text, guard=r.guard)
            await ctx.emit(r)
        return [r.action for r in results]

    async def _run_one(self, guard: BaseGuard, ctx: GuardContext) -> GuardResult:
        cfg = self.policy.cfg(guard.name)
        t0 = time.perf_counter()
        try:
            # 經 ConfigModel 取得逾時，才會套用各 Guard 自訂的預設值（例如 LLM 類 Guard 較長）；
            # 設定不合法時 ValidationError 一併依 on_error 處理。
            timeout = guard.parse_config(cfg).timeout
            res = await asyncio.wait_for(guard.check(ctx, cfg), timeout=timeout)
        except Exception as e:  # 逾時、模型錯誤都依 on_error 處理，不讓單一 Guard 拖垮請求
            action = (
                Action.BLOCK
                if guard.stage is not Stage.MEMORY and self.policy.on_error == "fail_closed"
                else Action.ALLOW
            )
            res = guard.result(action, reasons=[f"guard_error:{type(e).__name__}"])
        res.latency_ms = (time.perf_counter() - t0) * 1000
        return res
