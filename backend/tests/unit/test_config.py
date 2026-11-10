import pytest

from app.core.config import Settings


def test_default_models(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("DEFAULT_MODEL", raising=False)
    monkeypatch.delenv("JUDGE_MODEL", raising=False)

    settings = Settings(_env_file=None)

    assert settings.default_model == "ollama/breeze2:8b"
    assert settings.judge_model == "ollama/qwen3:4b-instruct"
