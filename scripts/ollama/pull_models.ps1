param(
    [switch]$Compose,
    [switch]$Check
)

$ErrorActionPreference = 'Stop'

function Invoke-Ollama {
    param([string[]]$Arguments)

    if ($Compose) {
        & docker compose --profile ollama exec -T ollama ollama @Arguments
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

$missing = $false
foreach ($model in @('breeze2:8b', 'qwen3:4b-instruct', 'llama-guard3:1b', 'bge-m3')) {
    $tag = $model
    if ($tag -notlike '*:*') {
        $tag = "${tag}:latest"
    }
    if ($installed -ccontains $tag) {
        continue
    }
    if ($Check) {
        Write-Warning "缺少 Ollama 模型：$tag"
        $missing = $true
    } elseif ($model -eq 'breeze2:8b') {
        $breezeSource = 'hf.co/mradermacher/Llama-Breeze2-8B-Instruct-Text-GGUF:Q4_K_M'
        if ($installed -cnotcontains $breezeSource) {
            Invoke-Ollama -Arguments @('pull', $breezeSource)
        }
        Invoke-Ollama -Arguments @('cp', $breezeSource, $model)
    } else {
        Invoke-Ollama -Arguments @('pull', $model)
    }
}
if ($missing) {
    throw '請確認離線套件包含完整 Ollama 模型。'
}
