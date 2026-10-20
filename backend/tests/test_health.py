import os

from fastapi.testclient import TestClient

os.environ.setdefault(
    "DATABASE_URL",
    "postgresql+asyncpg://blueteam:change-me@localhost:5432/blueteam",
)
os.environ.setdefault("REDIS_URL", "redis://localhost:6379/0")
os.environ.setdefault("JWT_SECRET", "test-only-placeholder-secret-at-least-32-bytes")
os.environ.setdefault("PII_SALT", "test-only-placeholder-salt")

from app.core.config import Settings  # noqa: E402
from app.main import app  # noqa: E402


def test_healthz_reports_ok() -> None:
    with TestClient(app) as client:
        response = client.get("/healthz")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_readyz_reports_loaded_guard_count() -> None:
    with TestClient(app) as client:
        response = client.get("/readyz")

        loaded = sum(len(group) for group in app.state.guards.values())

    assert response.status_code == 200
    assert response.json() == {"guards_loaded": loaded}
    assert loaded >= 2  # 至少有 input.normalize、input.size


def test_cors_allows_configured_frontend_origin() -> None:
    with TestClient(app) as client:
        response = client.options(
            "/healthz",
            headers={
                "Origin": "http://localhost:5173",
                "Access-Control-Request-Method": "GET",
            },
        )

    assert response.status_code == 200
    assert response.headers["access-control-allow-origin"] == "http://localhost:5173"


def test_settings_parse_comma_separated_cors_origins() -> None:
    configured = Settings(
        _env_file=None,
        database_url="postgresql+asyncpg://blueteam:change-me@localhost:5432/blueteam",
        redis_url="redis://localhost:6379/0",
        jwt_secret="test-only-placeholder-secret-at-least-32-bytes",
        pii_salt="test-only-placeholder-salt",
        cors_origins="http://localhost:5173,https://admin.example.test",
    )

    assert configured.cors_origins == [
        "http://localhost:5173",
        "https://admin.example.test",
    ]
