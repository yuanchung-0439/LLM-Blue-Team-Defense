#!/usr/bin/env bash
set -euo pipefail
cd "$(dirname "${BASH_SOURCE[0]}")"

fail() {
    printf '%s\n' "$*" >&2
    exit 1
}

[[ $# -le 1 && ( ${1:-} == "" || ${1:-} == stop ) ]] || fail "用法：./start.sh [stop]"
command -v docker >/dev/null || fail "請先安裝 Docker 與 Docker Compose。"
docker info >/dev/null 2>&1 || fail "Docker 尚未啟動，請啟動 Docker Desktop 或 Docker 服務。"
docker compose version >/dev/null 2>&1 || fail "請安裝 Docker Compose 外掛。"

export OFFLINE_DIR="${OFFLINE_DIR:-./offline}"
export COMPOSE_FILE=docker-compose.yml:docker-compose.offline.yml
if [[ ${1:-} == stop ]]; then
    docker compose --profile ollama stop
    exit
fi

if [[ ! -f .env ]]; then
    umask 077
    env_temp=$(mktemp .env.XXXXXX)
    trap 'rm -f "$env_temp"' EXIT
    new_env() {
        local db_password jwt_secret pii_salt admin analyst user01 user03
        db_password=$(openssl rand -hex 24) || return
        jwt_secret=$(openssl rand -hex 32) || return
        pii_salt=$(openssl rand -hex 24) || return
        admin=$(openssl rand -hex 12) || return
        analyst=$(openssl rand -hex 12) || return
        user01=$(openssl rand -hex 12) || return
        user03=$(openssl rand -hex 12) || return
        sed -e "s/^POSTGRES_PASSWORD=.*/POSTGRES_PASSWORD=$db_password/" \
            -e "s|^DATABASE_URL=.*|DATABASE_URL=postgresql+asyncpg://blueteam:$db_password@postgres:5432/blueteam|" \
            -e "s/^JWT_SECRET=.*/JWT_SECRET=$jwt_secret/" \
            -e "s/^PII_SALT=.*/PII_SALT=$pii_salt/" \
            -e "s/^SEED_ADMIN_PASSWORD=.*/SEED_ADMIN_PASSWORD=$admin/" \
            -e "s/^SEED_ANALYST_PASSWORD=.*/SEED_ANALYST_PASSWORD=$analyst/" \
            -e "s/^SEED_USER01_PASSWORD=.*/SEED_USER01_PASSWORD=$user01/" \
            -e "s/^SEED_USER03_PASSWORD=.*/SEED_USER03_PASSWORD=$user03/" .env.example
    }
    new_env > "$env_temp" || fail "無法產生 .env，請確認 openssl 可用。"
    ln "$env_temp" .env || [[ -f .env ]]
    rm -f "$env_temp"
    trap - EXIT
fi

images=$(docker compose --profile ollama config --images)
while IFS= read -r image; do
    if ! docker image inspect "$image" >/dev/null 2>&1; then
        [[ -f "$OFFLINE_DIR/images.tar" ]] || fail "缺少映像 $image，請搬入離線套件 images.tar。"
        docker image load -i "$OFFLINE_DIR/images.tar"
        break
    fi
done <<< "$images"
while IFS= read -r image; do
    docker image inspect "$image" >/dev/null 2>&1 || fail "離線套件缺少映像 $image。"
done <<< "$images"
[[ -d "$OFFLINE_DIR/hf-cache/hub" ]] || fail "缺少 HF 模型快取，請搬入 hf-cache 或先執行準備腳本。"
mkdir -p "$OFFLINE_DIR/models"
[[ -f "$OFFLINE_DIR/models/zh-injection/config.json" ]] ||
    printf '警告：離線套件沒有中文注入分類器，將只用 DeBERTa 判斷注入。\n' >&2

platform=$(uname -s)
compose=(docker compose)
ollama_ready() {
    curl -fsS --max-time 2 http://localhost:11434/api/tags >/dev/null 2>&1
}
if [[ $platform == Darwin ]] && ! ollama_ready; then
    open -a Ollama >/dev/null 2>&1 || fail "請預先安裝主機版 Ollama，以使用 Metal。"
    for ((attempt=0; attempt<30; attempt++)); do
        ollama_ready && break
        sleep 1
    done
    ollama_ready || fail "主機 Ollama 尚未就緒，請確認應用程式已啟動。"
fi

if ollama_ready; then
    export OLLAMA_BASE_URL=http://host.docker.internal:11434
    if ! OLLAMA_HOST=http://localhost:11434 bash scripts/ollama/pull_models.sh --check; then
        if [[ -d "$OFFLINE_DIR/ollama/models" ]]; then
            fail "請關閉 Ollama，把 $OFFLINE_DIR/ollama/models 合併至 ~/.ollama/models，再重啟 Ollama。"
        fi
        fail "請先在連網的機器執行 scripts/prepare_offline.sh --export。"
    fi
else
    [[ -d "$OFFLINE_DIR/ollama/models/manifests" ]] || fail "缺少 Ollama 模型，請搬入離線套件的 ollama 目錄。"
    export OLLAMA_BASE_URL=http://ollama:11434
    compose+=(--profile ollama)
    "${compose[@]}" up -d --no-build --pull never ollama
    for ((attempt=0; attempt<30; attempt++)); do
        "${compose[@]}" exec -T ollama ollama list >/dev/null 2>&1 && break
        sleep 1
    done
    bash scripts/ollama/pull_models.sh --compose --check || fail "請確認離線套件包含完整 Ollama 模型。"
fi

"${compose[@]}" up -d --no-build --pull never frontend
wait_ready() {
    local deadline=$((SECONDS + 300))
    printf '等待後端與前端就緒'
    while ! { curl -fsS --max-time 2 http://localhost:8000/readyz >/dev/null 2>&1 &&
        curl -fsS --max-time 2 http://localhost:5173/healthz >/dev/null 2>&1; }; do
        if ((SECONDS >= deadline)); then
            printf '\n服務就緒逾時。\n' >&2
            "${compose[@]}" logs --tail 50 backend
            exit 1
        fi
        printf '.'
        sleep 2
    done
    printf '\n'
}
wait_ready

db=("${compose[@]}" exec -T --user postgres postgres)
marker=/var/lib/postgresql/data/.offline-seeded
if ! "${db[@]}" test -f "$marker"; then
    printf '初始化展示資料…\n'
    "${compose[@]}" exec -T backend alembic upgrade head
    "${compose[@]}" exec -T backend python -m scripts.seed
    "${compose[@]}" exec -T backend python -m scripts.seed_knowledge
    # 啟動時載入的詞庫與規則需要讀取剛寫入的展示資料。
    "${compose[@]}" restart backend
    wait_ready
    "${db[@]}" touch "$marker"
    admin_password=$("${compose[@]}" exec -T backend printenv SEED_ADMIN_PASSWORD)
    if [[ -n $admin_password ]]; then
        printf '展示密碼：%s\n' "$admin_password"
    fi
fi
"${compose[@]}" up -d --no-build --pull never worker

printf '管理員帳號：admin\n設定檔：%s/.env\n開啟 http://localhost:5173\n' "$PWD"
if [[ $platform == Darwin ]]; then
    open http://localhost:5173 || true
elif command -v xdg-open >/dev/null; then
    xdg-open http://localhost:5173 || true
fi
