# 下載自訓練中文注入分類器（GitHub Release 附件），驗證 SHA-256 後解壓到本機模型目錄。
# 用法：powershell -ExecutionPolicy Bypass -File .\scripts\download_zh_model.ps1 [-Target 目錄]
# repo 為私人時需先 gh auth login，或設定有讀取權限的 GITHUB_TOKEN。
param(
    [string]$Target = (Join-Path $HOME '.cache/blueteam/models/zh-injection-mmbert')
)

$ErrorActionPreference = 'Stop'
$Tag = if ($env:ZH_MODEL_TAG) { $env:ZH_MODEL_TAG } else { 'v1.0.2' }
$Repo = if ($env:ZH_MODEL_REPO) { $env:ZH_MODEL_REPO } else { 'yuanchung-0439/LLM-Blue-Team-Defense' }
$Asset = 'zh-injection-mmbert.zip'
$Sha256 = '9ee3e597d1c2981a58ab60ad8b0e2453223a4e4089cf53a7b93ed7dc9efe33dc'

if ((Test-Path -LiteralPath (Join-Path $Target 'config.json')) -and (Test-Path -LiteralPath (Join-Path $Target 'model.safetensors'))) {
    Write-Host "中文注入分類器已存在：$Target"
    exit 0
}

$work = Join-Path ([IO.Path]::GetTempPath()) ([IO.Path]::GetRandomFileName())
New-Item -ItemType Directory -Path $work | Out-Null
try {
    $zip = Join-Path $work $Asset
    Write-Host "下載 $Asset（約 1.1 GB）…"
    $gh = Get-Command gh -ErrorAction SilentlyContinue
    $ghReady = $false
    if ($gh) { & gh auth status *> $null; $ghReady = ($LASTEXITCODE -eq 0) }
    if ($ghReady) {
        & gh release download $Tag -R $Repo -p $Asset -D $work
        if ($LASTEXITCODE -ne 0) { throw "gh release download 失敗（$LASTEXITCODE）" }
    } elseif ($env:GITHUB_TOKEN) {
        $headers = @{ Authorization = "Bearer $env:GITHUB_TOKEN" }
        $release = Invoke-RestMethod -Headers $headers -Uri "https://api.github.com/repos/$Repo/releases/tags/$Tag"
        $item = $release.assets | Where-Object { $_.name -eq $Asset } | Select-Object -First 1
        if (-not $item) { throw "Release $Tag 找不到 $Asset" }
        $headers['Accept'] = 'application/octet-stream'
        $ProgressPreference = 'SilentlyContinue'
        Invoke-WebRequest -Headers $headers -Uri $item.url -OutFile $zip
    } else {
        throw '請先執行 gh auth login，或設定 GITHUB_TOKEN 後再試。'
    }

    $actual = (Get-FileHash -Algorithm SHA256 -LiteralPath $zip).Hash.ToLowerInvariant()
    if ($actual -ne $Sha256) { throw "SHA-256 不符，檔案可能損毀：$actual" }

    $out = Join-Path $work 'out'
    Expand-Archive -LiteralPath $zip -DestinationPath $out
    New-Item -ItemType Directory -Force -Path (Split-Path -Parent $Target) | Out-Null
    if (Test-Path -LiteralPath $Target) { Remove-Item -Recurse -Force -LiteralPath $Target }
    Move-Item -LiteralPath $out -Destination $Target
    Write-Host "已安裝到 $Target"
} finally {
    Remove-Item -Recurse -Force -LiteralPath $work -ErrorAction SilentlyContinue
}
