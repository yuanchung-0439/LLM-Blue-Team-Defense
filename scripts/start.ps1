param(
    [ValidateSet('stop')]
    [string]$Action
)

$ErrorActionPreference = 'Stop'
. (Join-Path $PSScriptRoot 'offline.ps1')

function New-Secret([int]$Length) {
    $bytes = New-Object byte[] $Length
    $rng = [Security.Cryptography.RandomNumberGenerator]::Create()
    try {
        $rng.GetBytes($bytes)
        return [BitConverter]::ToString($bytes).Replace('-', '').ToLowerInvariant()
    } finally {
        $rng.Dispose()
    }
}

function Initialize-Env {
    if (Test-Path -LiteralPath '.env' -PathType Leaf) {
        return
    }

    $dbPassword = New-Secret 24
    $settings = @{
        POSTGRES_PASSWORD = $dbPassword
        DATABASE_URL = "postgresql+asyncpg://blueteam:${dbPassword}@postgres:5432/blueteam"
        JWT_SECRET = (New-Secret 32)
        PII_SALT = (New-Secret 24)
        SEED_ADMIN_PASSWORD = (New-Secret 12)
        SEED_ANALYST_PASSWORD = (New-Secret 12)
        SEED_USER01_PASSWORD = (New-Secret 12)
        SEED_USER03_PASSWORD = (New-Secret 12)
    }
    $contents = [IO.File]::ReadAllText((Join-Path $PWD.Path '.env.example'))
    foreach ($name in $settings.Keys) {
        $contents = $contents -replace "(?m)^$name=[^\r\n]*", "$name=$($settings[$name])"
    }

    $envPath = Join-Path $PWD.Path '.env'
    $tempPath = "$envPath.$([Guid]::NewGuid().ToString('N'))"
    try {
        New-Item -Path $tempPath -ItemType File | Out-Null
        $identity = [Security.Principal.WindowsIdentity]::GetCurrent().User
        $acl = Get-Acl -LiteralPath $tempPath
        $acl.SetAccessRuleProtection($true, $false)
        $rule = New-Object Security.AccessControl.FileSystemAccessRule($identity, 'FullControl', 'Allow')
        $acl.SetAccessRule($rule)
        Set-Acl -LiteralPath $tempPath -AclObject $acl
        [IO.File]::WriteAllText($tempPath, $contents, [Text.UTF8Encoding]::new($false))
        try {
            [IO.File]::Move($tempPath, $envPath)
        } catch [IO.IOException] {
            if (-not (Test-Path -LiteralPath $envPath -PathType Leaf)) {
                throw
            }
        }
    } finally {
        if (Test-Path -LiteralPath $tempPath) {
            Remove-Item -LiteralPath $tempPath
        }
    }
}

function Test-Image([string]$Image) {
    $ErrorActionPreference = 'SilentlyContinue'
    & docker image inspect $Image *> $null
    return ($LASTEXITCODE -eq 0)
}

function Wait-Ready {
    $timer = [Diagnostics.Stopwatch]::StartNew()
    Write-Host '等待後端與前端就緒' -NoNewline
    do {
        try {
            Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 'http://localhost:8000/readyz' |
                Out-Null
            Invoke-WebRequest -UseBasicParsing -TimeoutSec 2 'http://localhost:5173/healthz' |
                Out-Null
            Write-Host
            return
        } catch {
            Write-Host '.' -NoNewline
            Start-Sleep -Seconds 2
        }
    } while ($timer.Elapsed.TotalSeconds -lt 300)
    Write-Host
    & docker compose --profile ollama logs --tail 50 backend
    throw '服務就緒逾時。'
}

Push-Location (Join-Path $PSScriptRoot '..')
$originalComposeFile = $env:COMPOSE_FILE
$originalOfflineDir = $env:OFFLINE_DIR
$originalOllamaUrl = $env:OLLAMA_BASE_URL
try {
    Assert-Docker
    $env:COMPOSE_FILE = 'docker-compose.yml;docker-compose.offline.yml'
    if (-not $env:OFFLINE_DIR) {
        $env:OFFLINE_DIR = './offline'
    }
    $env:OLLAMA_BASE_URL = 'http://ollama:11434'

    if ($Action -eq 'stop') {
        Invoke-Compose --profile ollama stop
        return
    }

    Initialize-Env
    if (Get-Command nvidia-smi -ErrorAction SilentlyContinue) {
        $env:COMPOSE_FILE += ';docker-compose.gpu.yml'
        Write-Host '已啟用 Ollama 的 NVIDIA GPU 設定。'
    }

    $images = Invoke-Compose --profile ollama config --images | Select-Object -Unique
    foreach ($image in $images) {
        if (-not (Test-Image $image)) {
            $archive = Join-Path $env:OFFLINE_DIR 'images.tar'
            if (-not (Test-Path -LiteralPath $archive -PathType Leaf)) {
                throw "缺少映像 $image，請搬入離線套件 images.tar。"
            }
            & docker image load -i $archive
            if ($LASTEXITCODE -ne 0) {
                throw '無法載入離線映像。'
            }
            break
        }
    }
    foreach ($image in $images) {
        if (-not (Test-Image $image)) {
            throw "離線套件缺少映像 $image。"
        }
    }

    if (-not (Test-Path -LiteralPath (Join-Path $env:OFFLINE_DIR 'hf-cache/hub') -PathType Container)) {
        throw '缺少 HF 模型快取，請搬入 hf-cache 或先執行準備腳本。'
    }
    New-Item -ItemType Directory -Force -Path (Join-Path $env:OFFLINE_DIR 'models') | Out-Null
    if (-not (Test-Path -LiteralPath (Join-Path $env:OFFLINE_DIR 'models/zh-injection/config.json') -PathType Leaf)) {
        Write-Warning '離線套件沒有中文注入分類器，將只用 DeBERTa 判斷注入。'
    }
    if (-not (Test-Path -LiteralPath (Join-Path $env:OFFLINE_DIR 'ollama/models/manifests') -PathType Container)) {
        throw '缺少 Ollama 模型，請搬入離線套件的 ollama 目錄。'
    }

    Invoke-Compose --profile ollama up -d --no-build --pull never ollama
    Wait-Ollama
    & (Join-Path $PSScriptRoot 'ollama/pull_models.ps1') -Compose -Check
    Invoke-Compose --profile ollama up -d --no-build --pull never frontend
    Wait-Ready

    $marker = '/var/lib/postgresql/data/.offline-seeded'
    & docker compose --profile ollama exec -T --user postgres postgres test -f $marker
    if ($LASTEXITCODE -ne 0) {
        Write-Host '初始化展示資料…'
        Invoke-Compose --profile ollama exec -T backend alembic upgrade head
        Invoke-Compose --profile ollama exec -T backend python -m scripts.seed
        Invoke-Compose --profile ollama exec -T backend python -m scripts.seed_knowledge
        # 啟動時載入的詞庫與規則需要讀取剛寫入的展示資料。
        Invoke-Compose --profile ollama restart backend
        Wait-Ready
        Invoke-Compose --profile ollama exec -T --user postgres postgres touch $marker
        $adminPassword = Invoke-Compose --profile ollama exec -T backend printenv SEED_ADMIN_PASSWORD
        if ($adminPassword) {
            Write-Host "展示密碼：$adminPassword"
        }
    }
    Invoke-Compose --profile ollama up -d --no-build --pull never worker

    Write-Host '管理員帳號：admin'
    Write-Host "設定檔：$(Join-Path $PWD.Path '.env')"
    Write-Host '開啟 http://localhost:5173'
    Start-Process 'http://localhost:5173'
} catch {
    Write-Error $_.Exception.Message -ErrorAction Continue
    exit 1
} finally {
    $env:COMPOSE_FILE = $originalComposeFile
    $env:OFFLINE_DIR = $originalOfflineDir
    $env:OLLAMA_BASE_URL = $originalOllamaUrl
    Pop-Location
}
