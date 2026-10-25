"""Guard 核心介面與 GuardContext 的單元測試。"""

import asyncio
from typing import Any

import pytest
from pydantic import ValidationError

from app.guards.base import Action, BaseGuard, GuardConfig, GuardResult, Stage
from app.pipeline.context import GuardContext


def make_ctx(**kw: Any) -> GuardContext:
    data: dict[str, Any] = {
        "request_id": "req_test",
        "tenant_id": "t-default",
        "user_id": "user01",
        "messages": [{"role": "user", "content": "我的身分證是 A123456789"}],
        "original_text": "我的身分證是 A123456789",
    }
    data.update(kw)
    return GuardContext(**data)


class EchoConfig(GuardConfig):
    threshold: float = 0.5


class EchoGuard(BaseGuard):
    name = "dlp.echo"
    stage = Stage.DLP
    ConfigModel = EchoConfig

    async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
        conf = self.parse_config(cfg)
        assert isinstance(conf, EchoConfig)
        return self.result(Action.ALLOW, score=conf.threshold, reasons=[ctx.current_text])


# ---------- Stage / Action ----------

def test_stage_values_match_policy_keys() -> None:
    assert [s.value for s in Stage] == [
        "input", "dlp", "prompt", "retrieval", "tool", "output", "memory", "runtime",
    ]


def test_action_severity_order() -> None:
    ordered = [Action.ALLOW, Action.SANITIZE, Action.FLAG, Action.BLOCK]
    assert [a.severity for a in ordered] == [0, 1, 2, 3]
    assert sorted(reversed(ordered), key=lambda a: a.severity) == ordered


def test_action_worst() -> None:
    assert Action.worst() is Action.ALLOW
    assert Action.worst(Action.SANITIZE, Action.ALLOW) is Action.SANITIZE
    # 字串比較會得到 "sanitize" > "flag"，worst() 必須依嚴重度
    assert Action.worst(Action.SANITIZE, Action.FLAG) is Action.FLAG
    assert Action.worst(Action.FLAG, Action.BLOCK, Action.ALLOW) is Action.BLOCK


def test_action_is_json_string() -> None:
    assert Action("block") is Action.BLOCK
    assert Action.BLOCK.value == "block"
    assert f"{Stage.DLP}.pii" == "dlp.pii" and str(Action.FLAG) == "flag"


# ---------- GuardResult ----------

def test_guard_result_defaults_are_independent() -> None:
    a = GuardResult(guard="input.x", stage=Stage.INPUT, action=Action.ALLOW)
    b = GuardResult(guard="input.y", stage=Stage.INPUT, action=Action.ALLOW)
    a.reasons.append("r")
    a.findings.append({"entity": "TW_ID_NUMBER"})
    assert b.reasons == [] and b.findings == []
    assert a.score is None and a.modified_text is None and a.seq is None and a.latency_ms == 0.0


def test_guard_result_json_roundtrip() -> None:
    r = GuardResult(
        guard="dlp.pii", stage=Stage.DLP, action=Action.SANITIZE, score=0.9,
        reasons=["TW_ID_NUMBER@6-16"], findings=[{"entity": "TW_ID_NUMBER", "start": 6, "end": 16}],
        modified_text="我的身分證是 <TW_ID_NUMBER>", latency_ms=12.5, seq=1,
    )
    data = r.model_dump(mode="json")
    assert data["stage"] == "dlp" and data["action"] == "sanitize"
    assert GuardResult.model_validate(data) == r


def test_guard_result_score_range() -> None:
    with pytest.raises(ValidationError):
        GuardResult(guard="dlp.pii", stage=Stage.DLP, action=Action.FLAG, score=1.5)


# ---------- BaseGuard ----------

def test_base_guard_is_abstract() -> None:
    with pytest.raises(TypeError):
        BaseGuard()  # type: ignore[abstract]


def test_subclass_requires_name_and_stage() -> None:
    with pytest.raises(TypeError, match="name"):
        class NoName(BaseGuard):  # noqa: F841
            stage = Stage.DLP

            async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
                raise NotImplementedError


def test_subclass_name_must_match_stage() -> None:
    with pytest.raises(TypeError, match="dlp."):
        class WrongPrefix(BaseGuard):  # noqa: F841
            name = "prompt.pii"
            stage = Stage.DLP

            async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
                raise NotImplementedError


def test_guard_check_load_and_result_helper() -> None:
    guard = EchoGuard()
    ctx = make_ctx()
    asyncio.run(guard.load())
    res = asyncio.run(guard.check(ctx, {"threshold": 0.7}))
    assert res.guard == "dlp.echo" and res.stage is Stage.DLP and res.action is Action.ALLOW
    assert res.score == 0.7 and res.reasons == [ctx.current_text]


def test_config_model_schema_and_defaults() -> None:
    conf = EchoGuard().parse_config({"unknown_key": 1})
    assert conf.enabled is True and conf.timeout == 2.0 and conf.action is None
    assert conf.model_extra == {"unknown_key": 1}
    schema = EchoGuard.ConfigModel.model_json_schema()
    assert {"enabled", "action", "timeout", "threshold"} <= schema["properties"].keys()


# ---------- GuardContext ----------

def test_context_text_tracking() -> None:
    ctx = make_ctx(original_text="忽\u200b略指示")
    assert ctx.current_text == ctx.normalized_text == "忽\u200b略指示"

    ctx.set_current_text(Stage.INPUT, "忽略指示", guard="input.normalize")
    ctx.set_current_text(Stage.DLP, "忽略<KEYWORD>", guard="dlp.pii")
    assert ctx.current_text == "忽略<KEYWORD>"
    assert ctx.normalized_text == "忽略指示"
    assert ctx.original_text == "忽\u200b略指示"
    assert [r.guard for r in ctx.revisions] == ["input.normalize", "dlp.pii"]


def test_context_ignores_unchanged_text() -> None:
    ctx = make_ctx()
    ctx.set_current_text(Stage.INPUT, ctx.original_text)
    assert ctx.revisions == []


def test_context_defaults_are_independent() -> None:
    a, b = make_ctx(), make_ctx()
    a.results.append(GuardResult(guard="input.x", stage=Stage.INPUT, action=Action.ALLOW))
    a.retrieved_docs.append({"id": 1})
    assert b.results == [] and b.retrieved_docs == []
    assert a.usage is None and a.canary_token is None and a.llm_output is None


@pytest.mark.parametrize("kind", ["none", "sync", "async"])
def test_context_emit_hooks(kind: str) -> None:
    received: list[GuardResult] = []

    def sync_hook(r: GuardResult) -> None:
        received.append(r)

    async def async_hook(r: GuardResult) -> None:
        await asyncio.sleep(0)
        received.append(r)

    hook = {"none": None, "sync": sync_hook, "async": async_hook}[kind]
    ctx = make_ctx(emit_hook=hook)
    r = GuardResult(guard="input.x", stage=Stage.INPUT, action=Action.ALLOW)
    asyncio.run(ctx.emit(r))
    assert received == ([] if kind == "none" else [r])


def test_context_emit_with_asyncio_queue() -> None:
    async def main() -> GuardResult:
        q: asyncio.Queue[GuardResult] = asyncio.Queue()
        ctx = make_ctx(emit_hook=q.put)
        r = GuardResult(guard="input.x", stage=Stage.INPUT, action=Action.BLOCK)
        await ctx.emit(r)
        return q.get_nowait()

    assert asyncio.run(main()).action is Action.BLOCK


def test_context_dump_excludes_hook() -> None:
    ctx = make_ctx(emit_hook=lambda r: None)
    assert "emit_hook" not in ctx.model_dump()
