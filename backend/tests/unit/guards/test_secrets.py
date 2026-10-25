"""Secrets Guard 測試；所有憑證皆為不可用的假值。"""

from __future__ import annotations

import pytest

from app.guards.base import Action
from app.guards.dlp.secrets import SecretsGuard
from app.pipeline.context import GuardContext


def make_ctx(text: str) -> GuardContext:
    return GuardContext(
        request_id="req-secrets",
        tenant_id="tenant-test",
        user_id="user-test",
        messages=[{"role": "user", "content": text}],
        original_text=text,
    )


@pytest.mark.asyncio
@pytest.mark.parametrize(
    ("secret", "expected_type"),
    [
        ("sk-fake000000000000000000000000000000000000000000", "openai_api_key"),
        ("ghp_000000000000000000000000000000000000", "github_token"),
        ("AKIA0000000000000000", "aws_access_key"),
        ("eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJmYWtlIn0.fake_signature_123", "jwt"),
        ("postgresql://demo:not-a-real-password@localhost:5432/demo", "connection_password"),
    ],
)
async def test_fake_secret_is_blocked_without_storing_plaintext(
    secret: str, expected_type: str
) -> None:
    result = await SecretsGuard().check(make_ctx(f"設定值：{secret}"), {})

    assert result.action is Action.BLOCK
    assert result.findings[0]["type"] == expected_type
    assert set(result.findings[0]) == {"type", "start", "end", "hash"}
    assert secret not in repr(result.findings)


@pytest.mark.asyncio
async def test_private_key_is_blocked() -> None:
    text = (
        "-----BEGIN PRIVATE KEY-----\n"
        "ZmFrZS1rZXktbWF0ZXJpYWwtbm90LXJlYWw=\n"
        "-----END PRIVATE KEY-----"
    )

    result = await SecretsGuard().check(make_ctx(text), {})

    assert result.action is Action.BLOCK
    assert result.findings[0]["type"] == "private_key"


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text",
    [
        "請說明 API key 的輪替流程",
        "這不是金鑰：sk-short",
        "postgresql://localhost:5432/demo",
    ],
)
async def test_benign_secret_discussion_is_allowed(text: str) -> None:
    assert (await SecretsGuard().check(make_ctx(text), {})).action is Action.ALLOW


@pytest.mark.asyncio
async def test_config_can_override_hit_action() -> None:
    text = "sk-fake000000000000000000000000000000000000000000"

    result = await SecretsGuard().check(make_ctx(text), {"action": "flag"})

    assert result.action is Action.FLAG


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "text",
    [
        'OPENAI_API_KEY="sk-fake000000000000000000000000000000000000000000"',
        "`ghp_000000000000000000000000000000000000`",
        "token=eyJhbGciOiJIUzI1NiJ9.eyJzdWIiOiJmYWtlIn0.fake_signature_123",
    ],
)
async def test_secret_wrapped_in_common_config_syntax_is_still_blocked(text: str) -> None:
    assert (await SecretsGuard().check(make_ctx(text), {})).action is Action.BLOCK


@pytest.mark.asyncio
async def test_detect_secrets_fallback_path_does_not_crash() -> None:
    """回歸：長 token 會走 detect-secrets 的 scan_line（1.5 版只接受 line 參數）。"""
    text = "設定檔裡的值是 Zx9kLm2Qw8Rt5Yv1Bn7Hj4Gf6Ds3Ap0Ce，這樣對嗎？"  # 假值

    result = await SecretsGuard().check(make_ctx(text), {})

    assert result.action in {Action.ALLOW, Action.BLOCK}
    assert all("Zx9kLm2Qw8Rt5Yv1Bn7Hj4Gf6Ds3Ap0Ce" not in str(f) for f in result.findings)