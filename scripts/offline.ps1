function Assert-Docker {
    if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
        throw '請先安裝 Docker Desktop 與 Docker Compose。'
    }
    $ErrorActionPreference = 'SilentlyContinue'
    & docker info *> $null
    if ($LASTEXITCODE -ne 0) {
        throw 'Docker 尚未啟動，請啟動 Docker Desktop。'
    }
    & docker compose version *> $null
    if ($LASTEXITCODE -ne 0) {
        throw '請安裝 Docker Compose 外掛。'
    }
}

function Invoke-Compose {
    & docker compose @args
    if ($LASTEXITCODE -ne 0) {
        throw "Docker Compose 執行失敗（結束碼 $LASTEXITCODE）。"
    }
}

function Wait-Ollama {
    $ErrorActionPreference = 'SilentlyContinue'
    for ($attempt = 0; $attempt -lt 30; $attempt++) {
        & docker compose --profile ollama exec -T ollama ollama list *> $null
        if ($LASTEXITCODE -eq 0) {
            return
        }
        Start-Sleep -Seconds 1
    }
    throw '容器內的 Ollama 尚未就緒。'
}
