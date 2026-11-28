"""用替身驗證離線啟動與模型準備。"""

from pathlib import Path
from subprocess import CompletedProcess, run

import pytest

ROOT = Path(__file__).resolve().parents[3]


def test_prepare_cache_uses_guard_models_and_tolerates_optional_failure() -> None:
    from app.guards.input.size import SizeConfig
    from app.guards.prompt.injection import DEBERTA_MODEL, PG_MODEL
    from scripts.download_hf_models import prepare_cache

    models: list[str] = []
    encodings: list[str] = []

    def load_model(name: str) -> None:
        models.append(name)
        if name == PG_MODEL:
            raise PermissionError

    prepare_cache(load_model, encodings.append)
    assert models == [DEBERTA_MODEL, PG_MODEL]
    assert encodings == [SizeConfig().encoding_name]


def test_prepare_cache_fails_when_required_model_is_missing() -> None:
    from scripts.download_hf_models import prepare_cache

    def load_model(name: str) -> None:
        raise OSError(name)

    with pytest.raises(OSError):
        prepare_cache(load_model, lambda _: None)


@pytest.fixture
def offline_repo(tmp_path: Path) -> Path:
    (tmp_path / "start.sh").write_bytes((ROOT / "start.sh").read_bytes())
    (tmp_path / ".env.example").write_bytes((ROOT / ".env.example").read_bytes())
    return tmp_path


def test_stop_preserves_data(offline_repo: Path) -> None:
    result = run_start(offline_repo, "stop")
    assert result.returncode == 0, result.stderr
    assert "compose --profile ollama stop" in result.stdout
    assert " down" not in result.stdout
    assert not (offline_repo / ".env").exists()


def test_start_loads_images_and_seeds_after_ready(offline_repo: Path) -> None:
    bundle = offline_repo / "offline"
    (bundle / "hf-cache" / "hub").mkdir(parents=True)
    (bundle / "ollama" / "models" / "manifests").mkdir(parents=True)
    (bundle / "images.tar").touch()
    scripts = offline_repo / "scripts" / "ollama"
    scripts.mkdir(parents=True)
    (scripts / "pull_models.sh").write_bytes((ROOT / "scripts/ollama/pull_models.sh").read_bytes())

    result = run_start(offline_repo)
    assert result.returncode == 0, result.stderr
    trace = (offline_repo / "trace").read_text()
    assert trace.index("image load") < trace.index("up -d --no-build --pull never")
    assert trace.index("/readyz") < trace.index("alembic upgrade head")
    assert trace.index("/healthz") < trace.index("alembic upgrade head")
    assert trace.index("scripts.seed_knowledge") < trace.index("restart backend")
    assert trace.rindex("/readyz") < trace.index("touch")
    assert trace.index("touch") < trace.index("xdg-open")
    secrets = dict(
        line.split("=", 1)
        for line in (offline_repo / ".env").read_text().splitlines()
        if line and not line.startswith("#")
    )
    assert (offline_repo / ".env").stat().st_mode & 0o777 == 0o600
    assert len(secrets["JWT_SECRET"]) >= 32
    assert secrets["JWT_SECRET"] not in result.stdout
    assert secrets["POSTGRES_PASSWORD"] in secrets["DATABASE_URL"]
    assert secrets["SEED_ADMIN_PASSWORD"] in result.stdout

    second = run_start(offline_repo)
    assert second.returncode == 0, second.stderr
    trace = (offline_repo / "trace").read_text()
    assert "image load" not in trace
    assert "scripts.seed" not in trace
    assert secrets["SEED_ADMIN_PASSWORD"] not in second.stdout
    assert "xdg-open" in trace


def run_start(repo: Path, *args: str) -> CompletedProcess[str]:
    fake_bin = repo / "bin"
    fake_bin.mkdir(exist_ok=True)
    (repo / "trace").write_text("")
    commands = {
        "uname": "echo Linux",
        "curl": 'echo "curl $*" >> trace\ncase "$*" in */api/tags*) exit 1;; esac',
        "xdg-open": 'echo "xdg-open $*" >> trace',
        "docker": """
echo "docker $*" >> trace
case "$*" in
    'image inspect '*) test -f offline/loaded ;;
    'image load '*) touch offline/loaded ;;
    *'config --images') printf '%s\\n' blueteam-backend:offline blueteam-frontend:offline ;;
    *'ollama list') printf '%s\\n' breeze2:8b qwen3:4b-instruct llama-guard3:1b bge-m3:latest ;;
    *'printenv SEED_ADMIN_PASSWORD') sed -n 's/^SEED_ADMIN_PASSWORD=//p' .env ;;
    *'test -f '*) test -f offline/seeded ;;
    *'touch '*) touch offline/seeded ;;
    *' stop') echo "docker $*" ;;
esac
""",
    }
    for name, command in commands.items():
        executable = fake_bin / name
        executable.write_text(f"#!/bin/sh\n{command}\n")
        executable.chmod(0o755)
    return run(
        ["bash", "start.sh", *args], cwd=repo, capture_output=True, text=True,
        env={"PATH": f"{fake_bin}:/usr/bin:/bin"}, check=False, timeout=10,
    )
