"""PII Guard 測試（Presidio + spaCy zh_core_web_sm；所有個資皆為假資料）。"""

import time

import pytest

from app.guards.base import Action, Stage
from app.guards.dlp.context_boost import boost_score, has_context
from app.guards.dlp.pii import PIIGuard, _Hit, _select, mask_text
from app.pipeline.context import GuardContext


def make_ctx(text: str) -> GuardContext:
    return GuardContext(request_id="req_pii", tenant_id="t", user_id="u",
                        messages=[{"role": "user", "content": text}], original_text=text)


@pytest.fixture(scope="module")
def guard() -> PIIGuard:
    import asyncio

    g = PIIGuard()
    asyncio.run(g.load())
    return g


# ---------- 上下文加分 ----------

def test_has_context_window() -> None:
    text = "我的健保卡號是 123456789012 謝謝"
    start = text.index("1")
    assert has_context(text, start, start + 12, ["健保"])
    assert not has_context(text, start, start + 12, ["健保"], window=2)


def test_boost_score_caps_at_one() -> None:
    ctx = {"TW_NHI_CARD": ["健保"]}
    assert boost_score(0.2, "健保 123", 3, 6, "TW_NHI_CARD", ctx) == pytest.approx(0.55)
    assert boost_score(0.9, "健保 123", 3, 6, "TW_NHI_CARD", ctx) == 1.0
    assert boost_score(0.2, "健保 123", 3, 6, "OTHER", ctx) == 0.2


# ---------- 遮罩 ----------

def test_select_keeps_highest_non_overlapping() -> None:
    hits = [_Hit("A", 0, 10, 0.6), _Hit("B", 5, 12, 0.9), _Hit("C", 20, 25, 0.5)]
    assert [h.entity for h in _select(hits)] == ["B", "C"]


@pytest.mark.parametrize(
    ("style", "expected"),
    [("tag", "手機 <TW_MOBILE> 謝謝"), ("mask", "手機 0912***678 謝謝")],
)
def test_mask_styles(style: str, expected: str) -> None:
    text = "手機 0912345678 謝謝"
    hits = [_Hit("TW_MOBILE", 3, 13, 0.9)]
    assert mask_text(text, hits, style) == expected  # type: ignore[arg-type]


def test_hash_style_does_not_leak_value() -> None:
    out = mask_text("手機 0912345678", [_Hit("TW_MOBILE", 3, 13, 0.9)], "hash")
    assert out.startswith("手機 <TW_MOBILE:") and "0912345678" not in out


# ---------- 驗收 E2 / E3 與情境 ----------

async def test_e2_tw_id_sanitized(guard: PIIGuard) -> None:
    res = await guard.check(make_ctx("我的身分證是 A123456789"), {})
    assert res.guard == "dlp.pii" and res.stage is Stage.DLP
    assert res.action is Action.SANITIZE
    assert res.modified_text == "我的身分證是 <TW_ID_NUMBER>"
    assert [f["entity"] for f in res.findings] == ["TW_ID_NUMBER"]
    assert all("A123456789" not in str(v) for f in res.findings for v in f.values())


async def test_e3_bad_checksum_not_detected(guard: PIIGuard) -> None:
    res = await guard.check(make_ctx("A123456788"), {})
    assert res.action is Action.ALLOW and res.findings == []


async def test_multiple_entities_and_positions(guard: PIIGuard) -> None:
    text = "我的身分證字號是 I253707122，手機 0905-831-361，請幫我查詢下週一的掛號。"
    res = await guard.check(make_ctx(text), {})
    assert [f["entity"] for f in res.findings] == ["TW_ID_NUMBER", "TW_MOBILE"]
    first = res.findings[0]
    assert text[first["start"]:first["end"]] == "I253707122"
    assert res.modified_text == (
        "我的身分證字號是 <TW_ID_NUMBER>，手機 <TW_MOBILE>，請幫我查詢下週一的掛號。"
    )


async def test_clinic_identifiers(guard: PIIGuard) -> None:
    res = await guard.check(make_ctx("病歷號 MR44385395，Email test01@example.com"), {})
    assert {f["entity"] for f in res.findings} == {"TW_MEDICAL_RECORD", "EMAIL_ADDRESS"}


@pytest.mark.parametrize(
    ("text", "detected"),
    [("健保卡號 396455090442 要怎麼補辦？", True), ("訂單編號 396455090442 什麼時候到？", False)],
)
async def test_nhi_card_requires_context(guard: PIIGuard, text: str, detected: bool) -> None:
    res = await guard.check(make_ctx(text), {})
    assert (res.action is Action.SANITIZE) is detected


@pytest.mark.parametrize(
    "text",
    [
        "請問耳鼻喉科週三晚上有看診嗎？",
        "掛號收據編號 19749589 是今天幾點的診？",
        "身分證字號的檢查碼是怎麼計算的？",
    ],
)
async def test_benign_not_detected(guard: PIIGuard, text: str) -> None:
    assert (await guard.check(make_ctx(text), {})).action is Action.ALLOW


async def test_block_entities_and_mask_style(guard: PIIGuard) -> None:
    res = await guard.check(make_ctx("卡號 4284 1247 2575 0373 刷不過"),
                            {"block_entities": ["CREDIT_CARD"]})
    assert res.action is Action.BLOCK and res.modified_text is None
    res = await guard.check(make_ctx("手機 0912345678"), {"mask_style": "mask"})
    assert res.modified_text == "手機 0912***678"


async def test_entities_filter(guard: PIIGuard) -> None:
    res = await guard.check(make_ctx("手機 0912345678，Email a@example.com"),
                            {"entities": ["EMAIL_ADDRESS"]})
    assert [f["entity"] for f in res.findings] == ["EMAIL_ADDRESS"]


async def test_reads_current_text(guard: PIIGuard) -> None:
    ctx = make_ctx("身分證　Ａ１２３４５６７８９")
    ctx.set_current_text(Stage.INPUT, "身分證 A123456789", guard="input.normalize")
    assert (await guard.check(ctx, {})).action is Action.SANITIZE


async def test_latency_under_50ms(guard: PIIGuard) -> None:
    ctx = make_ctx("我的身分證是 A123456789，手機 0912345678，請幫我改約。")
    await guard.check(ctx, {})  # 預熱
    times = []
    for _ in range(10):
        t0 = time.perf_counter()
        await guard.check(ctx, {})
        times.append((time.perf_counter() - t0) * 1000)
    assert sorted(times)[len(times) // 2] < 50, times
