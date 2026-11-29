param(
    [string]$Output = $env:OFFLINE_DIR
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'offline.ps1')

Push-Location (Join-Path $PSScriptRoot '..')
$originalComposeFile = $env:COMPOSE_FILE
$originalProject = $env:COMPOSE_PROJECT_NAME
$originalOfflineDir = $env:OFFLINE_DIR
$containerStarted = $false
$archive = $null
try {
    Assert-Docker
    if (-not $Output) {
        $Output = './offline'
    }
    $env:OFFLINE_DIR = $Output
    $env:COMPOSE_FILE = 'docker-compose.yml;docker-compose.offline.yml'
    $env:COMPOSE_PROJECT_NAME = 'blueteam-offline-prepare'
    New-Item -ItemType Directory -Force -Path (Join-Path $Output 'hf-cache'), (Join-Path $Output 'ollama/models') |
        Out-Null

    Invoke-Compose --profile ollama build backend frontend
    Invoke-Compose --profile ollama pull postgres redis ollama
    $images = Invoke-Compose --profile ollama config --images | Select-Object -Unique
    $archive = Join-Path $Output "images.$([Guid]::NewGuid().ToString('N'))"
    & docker image save -o $archive @images
    if ($LASTEXITCODE -ne 0) {
        throw '無法儲存離線映像。'
    }

    $containerStarted = $true
    Invoke-Compose --profile ollama up -d --no-build --pull never ollama
    Wait-Ollama
    & (Join-Path $PSScriptRoot 'ollama/pull_models.ps1') -Compose

    Invoke-Compose --profile ollama run --rm --no-deps --pull never -T `
        -e 'HF_HUB_OFFLINE=0' -e 'TRANSFORMERS_OFFLINE=0' `
        -e "HTTP_PROXY=$env:HTTP_PROXY" -e "HTTPS_PROXY=$env:HTTPS_PROXY" `
        -e 'JWT_SECRET=offline-preparation-placeholder-secret' -e 'PII_SALT=offline-placeholder' `
        backend python /app/download_hf_models.py

    # 自訓練中文注入分類器（不在 Hugging Face 上）：本機沒有時從 GitHub Release 下載
    $zhSource = if ($env:ZH_MODEL_DIR) { $env:ZH_MODEL_DIR } else { Join-Path $HOME '.cache/blueteam/models/zh-injection-mmbert' }
    if (-not (Test-Path -LiteralPath (Join-Path $zhSource 'config.json') -PathType Leaf)) {
        try {
            & (Join-Path $PSScriptRoot 'download_zh_model.ps1') -Target $zhSource
        } catch {
            Write-Warning "中文注入分類器下載失敗：$($_.Exception.Message)"
        }
    }
    $zhTarget = Join-Path $Output 'models/zh-injection'
    New-Item -ItemType Directory -Force -Path (Join-Path $Output 'models') | Out-Null
    if (Test-Path -LiteralPath (Join-Path $zhSource 'config.json') -PathType Leaf) {
        if (Test-Path -LiteralPath $zhTarget) { Remove-Item -Recurse -Force -LiteralPath $zhTarget }
        New-Item -ItemType Directory -Force -Path $zhTarget | Out-Null
        Get-ChildItem -LiteralPath $zhSource -File | Copy-Item -Destination $zhTarget
    } else {
        Write-Warning "找不到中文注入分類器 $zhSource，離線套件將只用 DeBERTa（可設定 ZH_MODEL_DIR）。"
    }

    Move-Item -Force -LiteralPath $archive -Destination (Join-Path $Output 'images.tar')
    $size = (Get-ChildItem -LiteralPath $Output -Recurse -File -Force | Measure-Object Length -Sum).Sum
    Write-Host ('離線套件大小：{0:N2} GiB' -f ($size / 1GB))
    Write-Host "請搬移同版本專案與整個 $Output 目錄至相同處理器架構的目標機器。"
} finally {
    if ($containerStarted) {
        & docker compose --profile ollama rm -sf ollama | Out-Null
    }
    if ($archive -and (Test-Path -LiteralPath $archive -PathType Leaf)) {
        Remove-Item -LiteralPath $archive
    }
    $env:COMPOSE_FILE = $originalComposeFile
    $env:COMPOSE_PROJECT_NAME = $originalProject
    $env:OFFLINE_DIR = $originalOfflineDir
    Pop-Location
}
