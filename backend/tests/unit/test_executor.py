"""Pipeline executor 單元測試（全部使用假 Guard）。"""

import asyncio
import time
from dataclasses import dataclass, field
from typing import Any, Literal

import pytest

from app.guards.base import Action, BaseGuard, GuardConfig, GuardResult, Stage
from app.pipeline.context import GuardContext
from app.pipeline.decision import Decision, aggregate
from app.pipeline.executor import Pipeline


@dataclass
class FakePolicy:
    fail_fast: bool = True
    on_error: Literal["fail_open", "fail_closed"] = "fail_closed"
    disabled: set[str] = field(default_factory=set)
    cfgs: dict[str, dict[str, Any]] = field(default_factory=dict)

    def enabled(self, guard_name: str) -> bool:
        return guard_name not in self.disabled

    def cfg(self, guard_name: str) -> dict[str, Any]:
        return self.cfgs.get(guard_name, {})


def fake(name: str, stage: Stage, action: Action = Action.ALLOW, *, sleep: float = 0.0,
         rewrite: str | None = None, error: type[Exception] | None = None) -> BaseGuard:
    """產生假 Guard：可指定動作、延遲、改寫文字（`{}` 代入目前文字）或丟例外。"""

    guard_name, guard_stage = name, stage

    class Fake(BaseGuard):
        name = guard_name
        stage = guard_stage
        seen: list[str]

        async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
            self.seen.append(ctx.current_text)
            if sleep:
                await asyncio.sleep(sleep)
            if error is not None:
                raise error("boom")
            text = rewrite.format(ctx.current_text) if rewrite is not None else None
            return self.result(action, modified_text=text)

    g = Fake()
    g.seen = []
    return g


def make_ctx(text: str = "原文", **kw: Any) -> GuardContext:
    return GuardContext(request_id="req_t", tenant_id="t", user_id="u",
                        messages=[{"role": "user", "content": text}], original_text=text, **kw)


def run(pipe: Pipeline, ctx: GuardContext, output: bool = False) -> Decision:
    return asyncio.run(pipe.run_output(ctx) if output else pipe.run_input(ctx))


# ---------- 基本決策 ----------

def test_empty_pipeline_allows() -> None:
    ctx = make_ctx()
    d = run(Pipeline({}, FakePolicy()), ctx)
    assert d.action is Action.ALLOW and not d.blocked and d.stage is None and ctx.results == []


def test_worst_action_wins_and_seq_assigned() -> None:
    guards = {
        Stage.INPUT: [fake("input.a", Stage.INPUT)],
        Stage.DLP: [
            fake("dlp.a", Stage.DLP, Action.SANITIZE, rewrite="<M>"),
            fake("dlp.b", Stage.DLP, Action.FLAG),
        ],
        Stage.PROMPT: [fake("prompt.a", Stage.PROMPT)],
    }
    ctx = make_ctx()
    d = run(Pipeline(guards, FakePolicy()), ctx)
    assert d.action is Action.FLAG and d.stage is Stage.DLP and d.guard == "dlp.b"
    assert [r.guard for r in ctx.results] == ["input.a", "dlp.a", "dlp.b", "prompt.a"]
    assert [r.seq for r in ctx.results] == [0, 1, 2, 3]
    assert all(r.latency_ms >= 0 for r in ctx.results)


# ---------- fail_fast 短路 ----------

def test_fail_fast_short_circuits_later_stages() -> None:
    prompt_guard = fake("prompt.a", Stage.PROMPT)
    guards = {
        Stage.INPUT: [fake("input.a", Stage.INPUT)],
        Stage.DLP: [fake("dlp.kw", Stage.DLP, Action.BLOCK), fake("dlp.pii", Stage.DLP)],
        Stage.PROMPT: [prompt_guard],
    }
    ctx = make_ctx()
    d = run(Pipeline(guards, FakePolicy(fail_fast=True)), ctx)
    assert d.blocked and d.stage is Stage.DLP and d.guard == "dlp.kw"
    assert d.skipped == [Stage.PROMPT]
    assert prompt_guard.seen == []  # type: ignore[attr-defined]
    assert [r.guard for r in ctx.results] == ["input.a", "dlp.kw", "dlp.pii"]  # 同層仍完整跑完


def test_without_fail_fast_all_stages_run() -> None:
    prompt_guard = fake("prompt.a", Stage.PROMPT)
    guards = {Stage.DLP: [fake("dlp.kw", Stage.DLP, Action.BLOCK)], Stage.PROMPT: [prompt_guard]}
    d = run(Pipeline(guards, FakePolicy(fail_fast=False)), make_ctx())
    assert d.blocked and d.skipped == []
    assert len(prompt_guard.seen) == 1  # type: ignore[attr-defined]


# ---------- 文字傳遞 ----------

def test_sanitized_text_flows_to_next_stage() -> None:
    nxt = fake("prompt.a", Stage.PROMPT)
    guards = {
        Stage.INPUT: [fake("input.normalize", Stage.INPUT, Action.SANITIZE, rewrite="norm({})")],
        Stage.DLP: [fake("dlp.pii", Stage.DLP, Action.SANITIZE, rewrite="pii({})")],
        Stage.PROMPT: [nxt],
    }
    ctx = make_ctx("x")
    d = run(Pipeline(guards, FakePolicy()), ctx)
    assert d.action is Action.SANITIZE
    assert nxt.seen == ["pii(norm(x))"]  # type: ignore[attr-defined]
    assert ctx.current_text == "pii(norm(x))"
    assert ctx.normalized_text == "norm(x)" and ctx.original_text == "x"


def test_normalize_runs_before_other_input_guards() -> None:
    other = fake("input.size", Stage.INPUT, sleep=0.01)
    norm = fake("input.normalize", Stage.INPUT, Action.SANITIZE, rewrite="N")
    guards = {Stage.INPUT: [other, norm]}
    ctx = make_ctx("raw")
    run(Pipeline(guards, FakePolicy()), ctx)
    assert other.seen == ["N"]  # type: ignore[attr-defined]
    assert [r.guard for r in ctx.results] == ["input.normalize", "input.size"]


def test_normalize_block_short_circuits_input_stage() -> None:
    other = fake("input.size", Stage.INPUT)
    guards = {Stage.INPUT: [fake("input.normalize", Stage.INPUT, Action.BLOCK), other]}
    d = run(Pipeline(guards, FakePolicy()), make_ctx())
    assert d.blocked and other.seen == []  # type: ignore[attr-defined]
    assert d.skipped == [Stage.DLP, Stage.PROMPT]


# ---------- 逾時與錯誤 ----------

OnError = Literal["fail_open", "fail_closed"]
ON_ERROR_CASES = [("fail_closed", Action.BLOCK), ("fail_open", Action.ALLOW)]

@pytest.mark.parametrize(("on_error", "expected"), ON_ERROR_CASES)
def test_timeout_follows_on_error(on_error: OnError, expected: Action) -> None:
    pol = FakePolicy(on_error=on_error, cfgs={"dlp.slow": {"timeout": 0.05}})
    guards = {Stage.DLP: [fake("dlp.slow", Stage.DLP, sleep=1.0)]}
    ctx = make_ctx()
    t0 = time.perf_counter()
    d = run(Pipeline(guards, pol), ctx)
    assert time.perf_counter() - t0 < 0.5
    assert d.action is expected
    assert ctx.results[0].reasons == ["guard_error:TimeoutError"]


@pytest.mark.parametrize(("on_error", "expected"), ON_ERROR_CASES)
def test_exception_follows_on_error(on_error: OnError, expected: Action) -> None:
    guards = {Stage.PROMPT: [fake("prompt.bad", Stage.PROMPT, error=RuntimeError)]}
    ctx = make_ctx()
    d = run(Pipeline(guards, FakePolicy(on_error=on_error)), ctx)
    r = ctx.results[0]
    assert d.action is expected and r.guard == "prompt.bad" and r.stage is Stage.PROMPT
    assert r.reasons == ["guard_error:RuntimeError"]


def test_timeout_default_comes_from_config_model() -> None:
    class SlowConfig(GuardConfig):
        timeout: float = 0.05

    slow = fake("dlp.slow", Stage.DLP, sleep=1.0)
    type(slow).ConfigModel = SlowConfig
    ctx = make_ctx()
    t0 = time.perf_counter()
    d = run(Pipeline({Stage.DLP: [slow]}, FakePolicy()), ctx)  # 策略未指定 timeout
    assert time.perf_counter() - t0 < 0.5
    assert d.blocked and ctx.results[0].reasons == ["guard_error:TimeoutError"]


def test_invalid_config_follows_on_error() -> None:
    pol = FakePolicy(on_error="fail_open", cfgs={"dlp.a": {"timeout": -1}})
    ctx = make_ctx()
    d = run(Pipeline({Stage.DLP: [fake("dlp.a", Stage.DLP, Action.BLOCK)]}, pol), ctx)
    assert d.action is Action.ALLOW
    assert ctx.results[0].reasons == ["guard_error:ValidationError"]


# ---------- 平行與其他 ----------

def test_same_stage_runs_in_parallel() -> None:
    guards = {Stage.DLP: [fake(f"dlp.g{i}", Stage.DLP, sleep=0.2) for i in range(3)]}
    t0 = time.perf_counter()
    run(Pipeline(guards, FakePolicy()), make_ctx())
    elapsed = time.perf_counter() - t0
    assert 0.2 <= elapsed < 0.4  # ≈ 最慢者，而不是三者相加 0.6


def test_disabled_guard_is_skipped() -> None:
    off = fake("dlp.off", Stage.DLP, Action.BLOCK)
    ctx = make_ctx()
    d = run(Pipeline({Stage.DLP: [off]}, FakePolicy(disabled={"dlp.off"})), ctx)
    assert d.action is Action.ALLOW and off.seen == [] and ctx.results == []  # type: ignore[attr-defined]


def test_emit_receives_every_result_in_order() -> None:
    got: list[tuple[int | None, str]] = []
    guards = {
        Stage.INPUT: [fake("input.a", Stage.INPUT)],
        Stage.DLP: [fake("dlp.a", Stage.DLP), fake("dlp.b", Stage.DLP)],
    }
    ctx = make_ctx(emit_hook=lambda r: got.append((r.seq, r.guard)))
    run(Pipeline(guards, FakePolicy()), ctx)
    assert got == [(0, "input.a"), (1, "dlp.a"), (2, "dlp.b")]


def test_output_stage_and_decision_scoped_to_run() -> None:
    guards = {
        Stage.DLP: [fake("dlp.pii", Stage.DLP, Action.SANITIZE, rewrite="m")],
        Stage.OUTPUT: [fake("output.leak", Stage.OUTPUT)],
    }
    pipe = Pipeline(guards, FakePolicy())
    ctx = make_ctx()
    assert run(pipe, ctx).action is Action.SANITIZE
    d = run(pipe, ctx, output=True)
    assert d.action is Action.ALLOW  # 只看 output 這段的結果
    assert [r.seq for r in ctx.results] == [0, 1]


def test_output_stage_rewrites_llm_output_not_input() -> None:
    guards = {Stage.OUTPUT: [fake("output.pii", Stage.OUTPUT, Action.SANITIZE, rewrite="<MASKED>")]}
    ctx = make_ctx("使用者問題", llm_output="電話 0912345678")
    d = run(Pipeline(guards, FakePolicy()), ctx, output=True)
    assert d.action is Action.SANITIZE
    assert ctx.llm_output == "<MASKED>" and ctx.current_text == "使用者問題"


def test_aggregate_tie_keeps_first() -> None:
    rs = [GuardResult(guard=f"dlp.{n}", stage=Stage.DLP, action=Action.BLOCK) for n in "ab"]
    assert aggregate(rs).guard == "dlp.a"
    assert aggregate([]).action is Action.ALLOW
