"""PII、Keyword、Secrets 三個 DLP Guard 的合併整合測試。"""

from __future__ import annotations

import asyncio
import time
from typing import Any

import pytest

from app.db.repos.keywords import KeywordEntry
from app.guards.base import Action, GuardResult, Stage
from app.guards.dlp.keyword import KeywordGuard
from app.guards.dlp.pii import PIIGuard
from app.guards.dlp.secrets import SecretsGuard
from app.pipeline.context import GuardContext
from app.pipeline.executor import Pipeline
from app.policy.models import PolicySnapshot


def make_ctx(text: str) -> GuardContext:
    return GuardContext(
        request_id="req-dlp-merge",
        tenant_id="tenant-test",
        user_id="user-test",
        messages=[{"role": "user", "content": text}],
        original_text=text,
    )


def policy() -> PolicySnapshot:
    return PolicySnapshot(
        name="dlp-integration",
        guards={
            "dlp.pii": {"enabled": True},
            "dlp.keyword": {"enabled": True},
            "dlp.secrets": {"enabled": True},
        },
    )


@pytest.mark.asyncio
async def test_three_dlp_guards_merge_worst_action_and_keep_overlapping_findings() -> None:
    pii = PIIGuard()
    keyword = KeywordGuard(
        entries=[
            KeywordEntry(
                "A123456789", "exact", 4, "block", False, "confidential"
            )
        ]
    )
    secrets = SecretsGuard()
    await pii.load()
    await keyword.load()
    ctx = make_ctx(
        "病患身分證 A123456789；測試憑證 sk-FAKE0123456789ABCDEFGHIJ。"
    )
    pipeline = Pipeline({Stage.DLP: [pii, keyword, secrets]}, policy())

    decision = await pipeline.run_stage(Stage.DLP, ctx)

    assert decision is Action.BLOCK
    assert [result.guard for result in ctx.results] == [
        "dlp.pii",
        "dlp.keyword",
        "dlp.secrets",
    ]
    assert ctx.results[0].findings[0]["entity"] == "TW_ID_NUMBER"
    assert ctx.results[1].findings[0]["term"] == "A123456789"
    assert ctx.results[2].findings[0]["type"] == "openai_api_key"
    assert [result.guard for result in ctx.results if result.modified_text is not None] == [
        "dlp.pii"
    ]
    assert ctx.current_text == (
        "病患身分證 <TW_ID_NUMBER>；測試憑證 sk-FAKE0123456789ABCDEFGHIJ。"
    )


class _DelayedPIIGuard(PIIGuard):
    async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
        await asyncio.sleep(0.08)
        return await super().check(ctx, cfg)


class _DelayedKeywordGuard(KeywordGuard):
    async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
        await asyncio.sleep(0.08)
        return await super().check(ctx, cfg)


class _DelayedSecretsGuard(SecretsGuard):
    async def check(self, ctx: GuardContext, cfg: dict[str, Any]) -> GuardResult:
        await asyncio.sleep(0.08)
        return await super().check(ctx, cfg)


@pytest.mark.asyncio
async def test_three_dlp_guards_execute_in_parallel() -> None:
    pii = _DelayedPIIGuard()
    keyword = _DelayedKeywordGuard(entries=[])
    secrets = _DelayedSecretsGuard()
    await pii.load()
    await keyword.load()
    pipeline = Pipeline({Stage.DLP: [pii, keyword, secrets]}, policy())

    started = time.perf_counter()
    await pipeline.run_stage(Stage.DLP, make_ctx("一般掛號問題"))
    elapsed = time.perf_counter() - started

    assert 0.08 <= elapsed < 0.18
