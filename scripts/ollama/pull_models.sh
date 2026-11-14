#!/usr/bin/env bash
set -euo pipefail

ollama_cmd=(ollama)
case "${1:-}" in
    "") ;;
    --compose) ollama_cmd=(docker compose exec -T ollama ollama) ;;
    *)
        printf '用法：%s [--compose]\n' "$0" >&2
        exit 2
        ;;
esac

installed=$("${ollama_cmd[@]}" list)
has_model() {
    awk -v model="$1" '$1 == model { found = 1 } END { exit !found }' <<< "$installed"
}

breeze_source="hf.co/mradermacher/Llama-Breeze2-8B-Instruct-Text-GGUF:Q4_K_M"
if ! has_model breeze2:8b; then
    if ! has_model "$breeze_source"; then
        "${ollama_cmd[@]}" pull "$breeze_source"
    fi
    "${ollama_cmd[@]}" cp "$breeze_source" breeze2:8b
fi

for model in qwen3:4b-instruct llama-guard3:1b bge-m3; do
    tag=$model
    if [[ $tag != *:* ]]; then
        tag="$tag:latest"
    fi
    if ! has_model "$tag"; then
        "${ollama_cmd[@]}" pull "$model"
    fi
done
