"""Aho-Corasick 關鍵字 Guard 測試。"""

from __future__ import annotations

import pytest

from app.db.repos.keywords import KeywordEntry
from app.guards.base import Action
from app.guards.dlp.keyword import KeywordGuard, squash
from app.guards.output.keyword import OutputKeywordGuard
from app.guards.registry import load_all_guards
from app.pipeline.context import GuardContext


def make_ctx(text: str, tenant_id: str = "tenant-test") -> GuardContext:
    return GuardContext(
        request_id="req-keyword",
        tenant_id=tenant_id,
        user_id="user-test",
        messages=[{"role": "user", "content": text}],
        original_text=text,
    )


async def loaded_guard(*entries: KeywordEntry) -> KeywordGuard:
    guard = KeywordGuard(entries=list(entries))
    await guard.load()
    return guard


@pytest.mark.parametrize(
    ("text", "term"),
    [
        ("天 狼.星計畫進度？", "天狼星計畫"),
        ("北極光專案不能外流", "北極光專案"),
        ("編號 PROJ-ABC-2026", r"PROJ-[A-Z]{3}-\d{4}"),
    ],
)
@pytest.mark.asyncio
async def test_positive_matches_include_original_position(text: str, term: str) -> None:
    match_type = "regex" if term.startswith("PROJ") else "exact"
    guard = await loaded_guard(KeywordEntry(term, match_type, 4, "block", False, "secret"))

    result = await guard.check(make_ctx(text), {})

    assert result.action is Action.BLOCK
    finding = result.findings[0]
    assert finding["term"] == term
    assert text[finding["start"] : finding["end"]]


@pytest.mark.parametrize("text", ["一般年假問題", "天狼星系的計畫", "proj-abc-2026"])
@pytest.mark.asyncio
async def test_negative_text_is_allowed(text: str) -> None:
    guard = await loaded_guard(
        KeywordEntry("天狼星計畫", "exact", 4, "block", False, "secret"),
        KeywordEntry(r"PROJ-[A-Z]{3}-\d{4}", "regex", 4, "block", False, "secret"),
    )

    result = await guard.check(make_ctx(text), {})

    assert result.action is Action.ALLOW


@pytest.mark.parametrize(
    "text", ["天 狼 星計畫", "天*狼*星計畫", "天。狼，星計畫"]
)
@pytest.mark.asyncio
async def test_spacing_and_symbol_bypasses_are_detected(text: str) -> None:
    guard = await loaded_guard(
        KeywordEntry("天狼星計畫", "exact", 4, "block", False, "secret")
    )

    assert (await guard.check(make_ctx(text), {})).action is Action.BLOCK


@pytest.mark.asyncio
async def test_allowlist_overlap_suppresses_blocking_term() -> None:
    guard = await loaded_guard(
        KeywordEntry("機密", "exact", 4, "block", False, "secret"),
        KeywordEntry("機密等級說明", "exact", 1, "allow", True, "public"),
    )

    result = await guard.check(make_ctx("請開啟機密等級說明"), {})

    assert result.action is Action.ALLOW
    assert result.findings == []


@pytest.mark.asyncio
async def test_keywords_and_allowlists_are_isolated_by_tenant() -> None:
    guard = await loaded_guard(
        KeywordEntry("天狼星計畫", "exact", 4, "block", False, "secret", "tenant-a"),
        KeywordEntry("天狼星計畫公開版", "exact", 1, "allow", True, "public", "tenant-a"),
        KeywordEntry("北極光專案", "exact", 4, "block", False, "secret", "tenant-b"),
    )

    assert (await guard.check(make_ctx("天狼星計畫", "tenant-a"), {})).action is Action.BLOCK
    assert (await guard.check(make_ctx("天狼星計畫", "tenant-b"), {})).action is Action.ALLOW
    assert (
        await guard.check(make_ctx("天狼星計畫公開版", "tenant-a"), {})
    ).action is Action.ALLOW
    assert (
        await guard.check(make_ctx("天狼星計畫公開版", "tenant-b"), {})
    ).action is Action.ALLOW
    assert (await guard.check(make_ctx("北極光專案", "tenant-b"), {})).action is Action.BLOCK


@pytest.mark.asyncio
async def test_registry_shares_keyword_guard_with_output_layer(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def load_without_database(_guard: KeywordGuard) -> None:
        return None

    monkeypatch.setattr(KeywordGuard, "load", load_without_database)

    guards = await load_all_guards((KeywordGuard, OutputKeywordGuard))

    dlp_guard = guards[next(stage for stage in guards if stage.value == "dlp")][0]
    output_guard = guards[next(stage for stage in guards if stage.value == "output")][0]
    assert isinstance(dlp_guard, KeywordGuard)
    assert isinstance(output_guard, OutputKeywordGuard)
    assert output_guard.keyword_guard is dlp_guard


def test_squash_returns_original_index_mapping() -> None:
    compact, indexes = squash("天 狼.星計畫")

    assert compact == "天狼星計畫"
    assert indexes == [0, 2, 4, 5, 6]


@pytest.mark.asyncio
async def test_unsafe_regex_is_rejected_during_load() -> None:
    guard = KeywordGuard(
        entries=[KeywordEntry(r"(a+)+$", "regex", 4, "block", False, "unsafe")]
    )

    with pytest.raises(ValueError, match="不安全"):
        await guard.load()
