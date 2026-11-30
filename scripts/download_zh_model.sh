#!/usr/bin/env bash
# 下載自訓練中文注入分類器（GitHub Release 附件），驗證 SHA-256 後解壓到本機模型目錄。
# 用法：scripts/download_zh_model.sh [目標目錄]
# 公開 repo 可直接下載；已登入 gh 或設定 GITHUB_TOKEN 時改用驗證過的連線（私人 fork 需要）。
set -euo pipefail

TAG="${ZH_MODEL_TAG:-v1.0.2}"
REPO="${ZH_MODEL_REPO:-yuanchung-0439/LLM-Blue-Team-Defense}"
ASSET="zh-injection-mmbert.zip"
SHA256="9ee3e597d1c2981a58ab60ad8b0e2453223a4e4089cf53a7b93ed7dc9efe33dc"
target="${1:-$HOME/.cache/blueteam/models/zh-injection-mmbert}"

if [[ -f "$target/config.json" && -f "$target/model.safetensors" ]]; then
    printf '中文注入分類器已存在：%s\n' "$target"
    exit 0
fi

work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT

printf '下載 %s（約 1.1 GB）…\n' "$ASSET"
if command -v gh >/dev/null && gh auth status >/dev/null 2>&1; then
    gh release download "$TAG" -R "$REPO" -p "$ASSET" -D "$work"
elif [[ -n "${GITHUB_TOKEN:-}" ]]; then
    api="https://api.github.com/repos/$REPO/releases/tags/$TAG"
    asset_url=$(curl -fsSL -H "Authorization: Bearer $GITHUB_TOKEN" "$api" |
        python3 -c 'import json,sys; a=[x["url"] for x in json.load(sys.stdin)["assets"] if x["name"]==sys.argv[1]]; print(a[0] if a else "")' "$ASSET")
    [[ -n $asset_url ]] || { printf 'Release %s 找不到 %s。\n' "$TAG" "$ASSET" >&2; exit 1; }
    curl -fL --retry 3 -H "Authorization: Bearer $GITHUB_TOKEN" -H 'Accept: application/octet-stream' \
        -o "$work/$ASSET" "$asset_url"
else
    curl -fL --retry 3 -o "$work/$ASSET" "https://github.com/$REPO/releases/download/$TAG/$ASSET" || {
        printf '下載失敗。若 repo 為私人，請先執行 gh auth login，或設定 GITHUB_TOKEN 後再試。\n' >&2
        exit 1
    }
fi

if command -v sha256sum >/dev/null; then
    actual=$(sha256sum "$work/$ASSET" | cut -d' ' -f1)
else
    actual=$(shasum -a 256 "$work/$ASSET" | cut -d' ' -f1)
fi
[[ $actual == "$SHA256" ]] || { printf 'SHA-256 不符，檔案可能損毀：%s\n' "$actual" >&2; exit 1; }

mkdir -p "$work/out"
unzip -q "$work/$ASSET" -d "$work/out"
mkdir -p "$(dirname "$target")"
rm -rf "$target"
mv "$work/out" "$target"
printf '已安裝到 %s\n' "$target"
