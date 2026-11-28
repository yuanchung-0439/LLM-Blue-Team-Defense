#!/usr/bin/env bash
set -euo pipefail

ollama_cmd=(ollama)
check=false
for option in "$@"; do
    case "$option" in
        --compose) ollama_cmd=(docker compose --profile ollama exec -T ollama ollama) ;;
        --check) check=true ;;
        *)
            printf '用法：%s [--compose] [--check]\n' "$0" >&2
            exit 2
            ;;
    esac
done

installed=$("${ollama_cmd[@]}" list)
has_model() {
    awk -v model="$1" '$1 == model { found = 1 } END { exit !found }' <<< "$installed"
}

models=(breeze2:8b qwen3:4b-instruct llama-guard3:1b bge-m3)
missing=0
for model in "${models[@]}"; do
    tag=$model
    if [[ $tag != *:* ]]; then
        tag="$tag:latest"
    fi
    if has_model "$tag"; then
        continue
    fi
    if $check; then
        printf '缺少 Ollama 模型：%s\n' "$tag" >&2
        missing=1
    elif [[ $model == breeze2:8b ]]; then
        breeze_source="hf.co/mradermacher/Llama-Breeze2-8B-Instruct-Text-GGUF:Q4_K_M"
        if ! has_model "$breeze_source"; then
            "${ollama_cmd[@]}" pull "$breeze_source"
        fi
        "${ollama_cmd[@]}" cp "$breeze_source" "$model"
    else
        "${ollama_cmd[@]}" pull "$model"
    fi
done
exit "$missing"
