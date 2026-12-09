<#
.SYNOPSIS
  Stop FinAlly (Windows PowerShell).

.DESCRIPTION
  Removes the "finally" container but keeps the "finally-data" volume, so
  portfolio data persists. Safe to run repeatedly.
  To also delete all data: docker volume rm finally-data
#>
$ErrorActionPreference = 'Stop'

$Container = if ($env:FINALLY_CONTAINER) { $env:FINALLY_CONTAINER } else { 'finally' }

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Host 'Error: docker is not installed or not on PATH.' -ForegroundColor Red
    exit 1
}
docker info *> $null
if ($LASTEXITCODE -ne 0) {
    Write-Host 'Error: the Docker daemon is not running.' -ForegroundColor Red
    exit 1
}

docker container inspect $Container *> $null
if ($LASTEXITCODE -eq 0) {
    docker rm -f $Container | Out-Null
    Write-Host "Stopped and removed container '$Container' (data volume kept)."
} else {
    Write-Host "Container '$Container' is not running; nothing to do."
}
