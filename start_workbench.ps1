param(
    [int]$Port = 8765,
    [switch]$NoBrowser,
    [string]$Mirror = "https://pypi.tuna.tsinghua.edu.cn/simple"
)

$ErrorActionPreference = "Stop"
[Console]::OutputEncoding = [System.Text.Encoding]::UTF8

if ($env:WORKBENCH_PORT) {
    $parsedPort = 0
    if ([int]::TryParse($env:WORKBENCH_PORT, [ref]$parsedPort) -and $parsedPort -gt 0) {
        $Port = $parsedPort
    }
}
if ($env:WORKBENCH_NO_BROWSER -eq "1") {
    $NoBrowser = $true
}

function Find-SystemPython {
    $pyLauncher = Get-Command py -ErrorAction SilentlyContinue
    if ($pyLauncher) {
        try {
            $ver = & $pyLauncher.Source -3 -c "import sys; print(sys.executable)" 2>$null
            if ($LASTEXITCODE -eq 0 -and $ver -and (Test-Path $ver.Trim())) {
                return $ver.Trim()
            }
        } catch {}
    }
    foreach ($cmd in (Get-Command python -All -ErrorAction SilentlyContinue)) {
        if ($cmd.Source -and ($cmd.Source -notmatch "WindowsApps")) {
            try {
                $ver = & $cmd.Source -c "import sys; print(sys.executable)" 2>$null
                if ($LASTEXITCODE -eq 0 -and $ver -and (Test-Path $ver.Trim())) {
                    return $ver.Trim()
                }
            } catch {}
        }
    }
    return $null
}

function Find-FreePort([int]$StartPort) {
    for ($p = $StartPort; $p -le ($StartPort + 10); $p++) {
        $listener = $null
        try {
            $listener = [System.Net.Sockets.TcpListener]::new([System.Net.IPAddress]::Loopback, $p)
            $listener.Start()
            $listener.Stop()
            return $p
        } catch {
            if ($listener) { try { $listener.Stop() } catch {} }
        }
    }
    return $StartPort
}

try {
    $RepoRoot = $PSScriptRoot
    Set-Location $RepoRoot
    $env:PYTHONPATH = $RepoRoot

    Write-Host "============================================================" -ForegroundColor Cyan
    Write-Host "  二级圆柱齿轮减速器课程设计一键工作台 v1.1" -ForegroundColor Cyan
    Write-Host "============================================================" -ForegroundColor Cyan

    if ($env:WORKBENCH_PYTHON -and (Test-Path $env:WORKBENCH_PYTHON)) {
        $VenvPy = $env:WORKBENCH_PYTHON
    } else {
        $VenvPy = Join-Path $RepoRoot ".venv\Scripts\python.exe"
    }

    if (-not (Test-Path $VenvPy)) {
        Write-Host "[1/3] 首次启动，正在检测本机 Python 3.11+ 环境..." -ForegroundColor Yellow
        $sysPy = Find-SystemPython
        if (-not $sysPy) {
            throw "未检测到可用的 Python 3.11+。请先从 https://www.python.org/downloads/ 安装并勾选 Add Python to PATH。"
        }
        Write-Host "      已找到 Python: $sysPy"
        Write-Host "[2/3] 正在创建独立虚拟环境 .venv 并安装依赖（仅首次需要，约 1-3 分钟）..." -ForegroundColor Yellow
        & $sysPy -m venv (Join-Path $RepoRoot ".venv")
        if ($LASTEXITCODE -ne 0) { throw "创建虚拟环境失败。" }
        $reqFile = Join-Path $RepoRoot "requirements.txt"
        if ($Mirror) {
            & $VenvPy -m pip install -r $reqFile -i $Mirror
            if ($LASTEXITCODE -ne 0) {
                Write-Host "[提示] 国内镜像安装失败，正在尝试官方 PyPI..." -ForegroundColor Yellow
                & $VenvPy -m pip install -r $reqFile
            }
        } else {
            & $VenvPy -m pip install -r $reqFile
        }
        if ($LASTEXITCODE -ne 0) { throw "依赖安装失败，请检查网络连接后重试。" }
    }

    $ActualPort = Find-FreePort $Port
    if ($ActualPort -ne $Port) {
        Write-Host "[提示] 端口 $Port 已被占用，已自动切换至空闲端口 $ActualPort。" -ForegroundColor Yellow
    }
    $Url = "http://127.0.0.1:$ActualPort"
    Write-Host "[3/3] 正在启动服务: $Url （服务就绪后将自动打开浏览器）" -ForegroundColor Green
    Write-Host "      关闭本窗口即可停止服务。" -ForegroundColor Gray

    if (-not $NoBrowser) {
        Start-Job -ScriptBlock {
            param($TargetUrl)
            $readyUrl = "$TargetUrl/api/env"
            for ($i = 0; $i -lt 100; $i++) {
                try {
                    $resp = Invoke-WebRequest -Uri $readyUrl -UseBasicParsing -TimeoutSec 2 -ErrorAction Stop
                    if ($resp.StatusCode -eq 200) {
                        Start-Process $TargetUrl
                        break
                    }
                } catch {
                    Start-Sleep -Milliseconds 300
                }
            }
        } -ArgumentList $Url | Out-Null
    }

    & $VenvPy -m uvicorn apps.course_design_workbench.server:app --host 127.0.0.1 --port $ActualPort
    if ($LASTEXITCODE -ne 0) {
        throw "工作台服务异常退出（退出码 $LASTEXITCODE）。"
    }
} catch {
    Write-Host ""
    Write-Host "[错误] $($_.Exception.Message)" -ForegroundColor Red
    Write-Host "按回车键退出..."
    if (-not $env:WORKBENCH_NO_BROWSER) { [void](Read-Host) }
    exit 1
}
