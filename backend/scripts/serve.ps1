param(
  [int]$Port = 8010,
  [switch]$Reload
)

$ErrorActionPreference = "Stop"
$backendRoot = Split-Path -Parent $PSScriptRoot
Set-Location $backendRoot

function Stop-PortListener {
  param([int]$ListenPort)
  $lines = netstat -ano | Select-String ":$ListenPort\s+.*LISTENING"
  foreach ($line in $lines) {
    $procId = ($line -split "\s+")[-1]
    if ($procId -match "^\d+$") {
      Write-Host "Stopping process $procId on port $ListenPort..."
      Stop-Process -Id ([int]$procId) -Force -ErrorAction SilentlyContinue
    }
  }
  Start-Sleep -Milliseconds 400
}

Stop-PortListener -ListenPort $Port

$uvicorn = Join-Path $backendRoot ".venv\Scripts\uvicorn.exe"
if (-not (Test-Path $uvicorn)) {
  throw "Missing venv. Run: python -m venv .venv; .\.venv\Scripts\pip install -r requirements.txt"
}

$args = @("app.main:app", "--host", "127.0.0.1", "--port", "$Port")
if ($Reload) {
  # Avoid watching .venv to prevent reload loops on pip installs.
  $args += @("--reload", "--reload-dir", "app", "--reload-dir", "scripts")
}

Write-Host "Starting StormSage API on http://127.0.0.1:$Port"
& $uvicorn @args
