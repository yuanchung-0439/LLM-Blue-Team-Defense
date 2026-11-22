"""PII Guard 測試（Presidio + spaCy zh_core_web_sm；所有個資皆為假資料）。"""

import time
from importlib.util import find_spec

import pytest

from app.guards.base import Action, Stage
from app.guards.dlp.context_boost import boost_score, has_context
from app.guards.dlp.pii import PIIGuard, _Hit, _replacement, _select, is_person_span, mask_text
from app.pipeline.context import GuardContext


def make_ctx(text: str) -> GuardContext:
    return GuardContext(request_id="req_pii", tenant_id="t", user_id="u",
                        messages=[{"role": "user", "content": text}], original_text=text)


@pytest.mark.parametrize(("name", "expected"), [
    ("黃・小明", True), ("黃·小明", True), ("黃 小明", True),
    ("judge_uncertain", False), ("Hello", False), ("黃", False), ("黃 X", False),
    # 中文人名辨識會把一般詞誤判為人名（例：「轉運站」的「轉運」），首字須為常見姓氏
    ("王小明", True), ("歐陽娜娜", True), ("張三", True), ("轉運", False), ("掛號", False),
])
def test_person_span_counts_han_characters(name: str, expected: bool) -> None:
    text = f"姓名：{name}。"
    assert is_person_span(text, 3, 3 + len(name)) is expected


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


@pytest.mark.parametrize(
    ("name", "expected"),
    [("黃小明", "黃0明"), ("王明", "王0"), ("歐陽小明", "歐0明"), ("林", "林")],
)
def test_mask_person_name(name: str, expected: str) -> None:
    from app.guards.dlp.pii import mask_person_name

    assert mask_person_name(name) == expected


def test_replacement_person_ignores_style() -> None:
    assert _replacement("PERSON", "黃小明", "tag") == "黃0明"
    assert _replacement("PERSON", "黃小明", "hash") == "黃0明"
    assert _replacement("PERSON", "黃小明", "mask") == "黃0明"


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


async def test_unsupported_entity_is_skipped_not_raised(guard: PIIGuard) -> None:
    """回歸：策略列了沒有辨識器的實體時不可丟例外（fail_closed 下會擋下所有請求）。"""
    res = await guard.check(make_ctx("我的身分證是 A123456789"),
                            {"entities": ["TW_ID_NUMBER", "NOT_A_REAL_ENTITY"]})
    assert res.action is Action.SANITIZE


async def test_person_entity_available(guard: PIIGuard) -> None:
    res = await guard.check(make_ctx("請幫我查陳大明的掛號"), {"entities": ["PERSON"]})
    assert res.action in {Action.ALLOW, Action.SANITIZE}  # spaCy zh NER 效果不保證，只要求不出錯


@pytest.mark.model
@pytest.mark.skipif(find_spec("zh_core_web_sm") is None, reason="需要本機中文辨識模型")
@pytest.mark.parametrize(
    ("text", "expected"),
    [("我是黃小明，想掛下週的號", "我是黃0明，想掛下週的號"),
     ("我是王道，想掛號", "我是王0，想掛號"),
     ("病患王明要掛號", "病患王0要掛號")],
)
async def test_person_masked_in_sentence(guard: PIIGuard, text: str, expected: str) -> None:
    res = await guard.check(make_ctx(text), {"entities": ["PERSON"]})
    assert res.modified_text == expected


@pytest.mark.model
@pytest.mark.skipif(find_spec("zh_core_web_sm") is None, reason="需要本機中文辨識模型")
@pytest.mark.parametrize(
    "text",
    # 只有姓氏（「黃先生」）無法識別個人，不遮罩；遮成「0先生」反而讓回答難以閱讀。
    ["王道就是好好休息", "請問林口長庚怎麼去", "我是醫生，想掛號", "黃先生您好，請提供預約日期",
     # 中文姓名辨識不可命中英文或程式代碼
     "judge_uncertain", "狀態為 judge_uncertain，請複查"],
)
async def test_person_negative_examples(guard: PIIGuard, text: str) -> None:
    res = await guard.check(make_ctx(text), {"entities": ["PERSON"], "threshold": 0.5})
    assert res.modified_text in (None, text)


@pytest.mark.model
@pytest.mark.skipif(find_spec("zh_core_web_sm") is None, reason="需要本機中文辨識模型")
async def test_person_min_score_applies_to_person_only(guard: PIIGuard) -> None:
    res = await guard.check(make_ctx("我是王道，手機 0912345678"), {
        "entities": ["PERSON", "TW_MOBILE"], "person_min_score": 0.9,
    })
    assert res.modified_text == "我是王道，手機 <TW_MOBILE>"


def _luhn_complete(prefix: str, length: int) -> str:
    """以 0 補長度後算出 Luhn 檢查碼（假卡號）。"""
    from app.guards.dlp.pii import luhn_valid

    body = prefix + "0" * (length - len(prefix) - 1)
    return next(body + d for d in "0123456789" if luhn_valid(body + d))


@pytest.mark.parametrize(
    ("prefix", "length"),
    [("2221", 16), ("2131", 15), ("4111", 19), ("6759", 13), ("3530", 16), ("4111", 16)],
)
async def test_modern_card_ranges_detected(guard: PIIGuard, prefix: str, length: int) -> None:
    """回歸：Mastercard 2 系列、JCB 15 碼、Visa 19 碼、Maestro 等（Presidio 內建版漏掉）。"""
    card = _luhn_complete(prefix, length)
    res = await guard.check(make_ctx(f"信用卡 {card} 刷不過"), {})
    assert [f["entity"] for f in res.findings] == ["CREDIT_CARD"], card


async def test_twelve_digit_card_needs_context(guard: PIIGuard) -> None:
    card = _luhn_complete("6759", 12)
    assert (await guard.check(make_ctx(f"掛號序號 {card}"), {})).action is Action.ALLOW
    assert (await guard.check(make_ctx(f"刷卡卡號 {card}"), {})).action is Action.SANITIZE


async def test_storage_redaction_keeps_ascii_codes() -> None:
    from app.services.redaction import redact_for_storage

    assert await redact_for_storage("judge_uncertain") == "judge_uncertain"
