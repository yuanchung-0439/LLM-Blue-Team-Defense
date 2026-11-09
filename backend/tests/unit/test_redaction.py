"""稽核儲存遮罩測試。"""

from unittest.mock import Mock

import pytest
from presidio_analyzer import RecognizerResult

from app.core.config import settings
from app.services import redaction


@pytest.fixture(autouse=True)
def models_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "guard_models_enabled", False)


async def test_redact_for_storage_masks_tw_id_and_phone() -> None:
    out = await redaction.redact_for_storage("身分證 A123456789，手機 0912345678")
    assert out == "身分證 <TW_ID_NUMBER>，手機 <TW_MOBILE>"


async def test_redact_for_storage_is_idempotent() -> None:
    once = await redaction.redact_for_storage("手機 0912345678")
    assert once == "手機 <TW_MOBILE>"
    assert await redaction.redact_for_storage(once) == once


async def test_redact_for_storage_masks_secret() -> None:
    out = await redaction.redact_for_storage(
        "key=sk-fake000000000000000000000000000000000000000000"
    )
    assert out == "key=<SECRET>"


async def test_secret_mask_covers_overlapping_pii() -> None:
    out = await redaction.redact_for_storage("postgresql://demo:0912345678@db.example/test")
    assert out == "<SECRET>"


@pytest.mark.parametrize("value", [None, ""])
async def test_empty_values_are_preserved(value: str | None) -> None:
    assert await redaction.redact_for_storage(value) == value


async def test_disabled_models_use_regex_only(monkeypatch: pytest.MonkeyPatch) -> None:
    load = Mock(side_effect=AssertionError("停用模型時不應載入 analyzer"))
    monkeypatch.setattr(redaction, "get_shared_analyzer", load)

    assert await redaction.redact_for_storage("健保卡 396455090442") == "健保卡 <TW_NHI_CARD>"
    load.assert_not_called()


async def test_analyzer_load_failure_uses_regex(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "guard_models_enabled", True)
    monkeypatch.setattr(redaction, "is_package", Mock(return_value=True))
    load = Mock(side_effect=RuntimeError)
    monkeypatch.setattr(redaction, "get_shared_analyzer", load)

    assert await redaction.redact_for_storage("A123456789") == "<TW_ID_NUMBER>"
    load.assert_called_once_with()


async def test_shared_analyzer_masks_person_and_preserves_existing_mask(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(settings, "guard_models_enabled", True)
    monkeypatch.setattr(redaction, "is_package", Mock(return_value=True))
    analyzer = Mock()
    analyzer.get_supported_entities.return_value = ["PERSON"]
    analyzer.analyze.return_value = [
        RecognizerResult(entity_type="PERSON", start=2, end=5, score=0.85)
    ]
    monkeypatch.setattr(redaction, "get_shared_analyzer", lambda: (analyzer, {}))

    once = await redaction.redact_for_storage("我是黃小明")
    assert once == "我是黃0明"
    assert await redaction.redact_for_storage(once) == once
    assert analyzer.analyze.call_args.kwargs["entities"] == ["PERSON"]
