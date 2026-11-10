param(
    [switch]$Compose
)

$ErrorActionPreference = 'Stop'

function Invoke-Ollama {
    param([string[]]$Arguments)

    if ($Compose) {
        & docker compose exec -T ollama ollama @Arguments
    } else {
        & ollama @Arguments
    }
    if ($LASTEXITCODE -ne 0) {
        throw "Ollama $($Arguments[0]) 執行失敗（結束碼 $LASTEXITCODE）。"
    }
}

$installed = Invoke-Ollama -Arguments @('list') | ForEach-Object {
    ($_.Trim() -split '\s+')[0]
}

$breezeSource = 'hf.co/mradermacher/Llama-Breeze2-8B-Instruct-Text-GGUF:Q4_K_M'
if ($installed -cnotcontains 'breeze2:8b') {
    if ($installed -cnotcontains $breezeSource) {
        Invoke-Ollama -Arguments @('pull', $breezeSource)
    }
    Invoke-Ollama -Arguments @('cp', $breezeSource, 'breeze2:8b')
}

foreach ($model in @('qwen3:4b-instruct', 'llama-guard3:1b', 'bge-m3')) {
    $tag = $model
    if ($tag -notlike '*:*') {
        $tag = "${tag}:latest"
    }
    if ($installed -cnotcontains $tag) {
        Invoke-Ollama -Arguments @('pull', $model)
    }
}
