#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")/.."

export_models=false
while [[ $# -gt 0 ]]; do
    case "$1" in
        --export) export_models=true; shift ;;
        --output)
            [[ $# -ge 2 && -n $2 ]] || { printf '請指定離線套件目錄。\n' >&2; exit 2; }
            OFFLINE_DIR=$2
            shift 2
            ;;
        *) printf '用法：%s [--export] [--output 目錄]\n' "$0" >&2; exit 2 ;;
    esac
done
command -v docker >/dev/null && docker info >/dev/null 2>&1 &&
    docker compose version >/dev/null 2>&1 || {
    printf '請安裝 Docker 與 Docker Compose，並啟動 Docker。\n' >&2
    exit 1
}

export OFFLINE_DIR="${OFFLINE_DIR:-./offline}"
export COMPOSE_FILE=docker-compose.yml:docker-compose.offline.yml
export COMPOSE_PROJECT_NAME=blueteam-offline-prepare
mkdir -p "$OFFLINE_DIR/hf-cache"
compose=(docker compose --profile ollama)
"${compose[@]}" build backend frontend
"${compose[@]}" pull postgres redis ollama

archive=$(mktemp "$OFFLINE_DIR/images.XXXXXX")
container_started=false
cleanup() {
    rm -f "$archive"
    if $container_started; then
        "${compose[@]}" rm -sf ollama >/dev/null
    fi
}
trap cleanup EXIT
image_list=$("${compose[@]}" config --images | sort -u)
images=()
while IFS= read -r image; do
    images+=("$image")
done <<< "$image_list"
docker image save -o "$archive" "${images[@]}"

if [[ $(uname -s) == Darwin ]] ||
    curl -fsS --max-time 2 http://localhost:11434/api/tags >/dev/null 2>&1; then
    if ! curl -fsS --max-time 2 http://localhost:11434/api/tags >/dev/null 2>&1; then
        printf '請安裝並啟動主機版 Ollama，再執行準備腳本。\n' >&2
        exit 1
    fi
    OLLAMA_HOST=http://localhost:11434 bash scripts/ollama/pull_models.sh
    if $export_models; then
        mkdir -p "$OFFLINE_DIR/ollama/models"
        cp -R "${OLLAMA_MODELS:-$HOME/.ollama/models}/." "$OFFLINE_DIR/ollama/models/"
    fi
else
    mkdir -p "$OFFLINE_DIR/ollama/models"
    container_started=true
    "${compose[@]}" up -d --no-build --pull never ollama
    for ((attempt=0; attempt<30; attempt++)); do
        "${compose[@]}" exec -T ollama ollama list >/dev/null 2>&1 && break
        sleep 1
    done
    bash scripts/ollama/pull_models.sh --compose
fi

"${compose[@]}" run --rm --no-deps --pull never -T \
    -e HF_HUB_OFFLINE=0 -e TRANSFORMERS_OFFLINE=0 \
    -e HTTP_PROXY="${HTTP_PROXY:-}" -e HTTPS_PROXY="${HTTPS_PROXY:-}" \
    -e JWT_SECRET=offline-preparation-placeholder-secret -e PII_SALT=offline-placeholder \
    backend python /app/download_hf_models.py

# 自訓練中文注入分類器（不在 Hugging Face 上）：本機沒有時從 GitHub Release 下載
zh_source="${ZH_MODEL_DIR:-$HOME/.cache/blueteam/models/zh-injection-mmbert}"
if [[ ! -f "$zh_source/config.json" ]]; then
    bash scripts/download_zh_model.sh "$zh_source" ||
        printf '警告：中文注入分類器下載失敗。\n' >&2
fi
mkdir -p "$OFFLINE_DIR/models"
if [[ -f "$zh_source/config.json" ]]; then
    rm -rf "$OFFLINE_DIR/models/zh-injection"
    mkdir -p "$OFFLINE_DIR/models/zh-injection"
    find "$zh_source" -maxdepth 1 -type f -exec cp {} "$OFFLINE_DIR/models/zh-injection/" \;
else
    printf '警告：找不到中文注入分類器 %s，離線套件將只用 DeBERTa（可設定 ZH_MODEL_DIR）。\n' "$zh_source" >&2
fi

mv -f "$archive" "$OFFLINE_DIR/images.tar"
du -sh "$OFFLINE_DIR"
printf '請搬移同版本專案與整個 %s 目錄至相同處理器架構的目標機器。\n' "$OFFLINE_DIR"
if [[ ! -d "$OFFLINE_DIR/ollama/models" ]]; then
    printf '主機版 Ollama 模型留在本機；搬到另一台機器時請加上 --export。\n'
fi
