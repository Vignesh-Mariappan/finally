<#
.SYNOPSIS
  Start FinAlly in Docker (Windows PowerShell).

.DESCRIPTION
  Builds the "finally" image if it is missing (or when -Build / --build is given),
  replaces any existing "finally" container, and runs it on port 8000 with the
  "finally-data" volume and the repo-root .env file. Idempotent.

.EXAMPLE
  .\scripts\start_windows.ps1
  .\scripts\start_windows.ps1 -Build
  .\scripts\start_windows.ps1 -NoOpen
#>
[CmdletBinding()]
param(
    [switch]$Build,
    [switch]$NoOpen,
    [Parameter(ValueFromRemainingArguments = $true)]
    [string[]]$Rest
)

$ErrorActionPreference = 'Stop'

# Accept the same GNU-style flags as start_mac.sh.
foreach ($arg in $Rest) {
    switch ($arg) {
        '--build'   { $Build = $true }
        '--no-open' { $NoOpen = $true }
        default     { Write-Host "Unknown option: $arg (use -Build / --build, -NoOpen / --no-open)" -ForegroundColor Red; exit 2 }
    }
}

$Image     = if ($env:FINALLY_IMAGE)     { $env:FINALLY_IMAGE }     else { 'finally' }
$Container = if ($env:FINALLY_CONTAINER) { $env:FINALLY_CONTAINER } else { 'finally' }
$Volume    = if ($env:FINALLY_VOLUME)    { $env:FINALLY_VOLUME }    else { 'finally-data' }
$Port      = if ($env:FINALLY_PORT)      { $env:FINALLY_PORT }      else { '8000' }

$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

function Fail([string]$Message) {
    Write-Host "Error: $Message" -ForegroundColor Red
    exit 1
}

if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Fail 'docker is not installed or not on PATH.'
}
docker info *> $null
if ($LASTEXITCODE -ne 0) {
    Fail 'the Docker daemon is not running. Start Docker Desktop and retry.'
}

$EnvFile = Join-Path $Root '.env'
if (-not (Test-Path $EnvFile)) {
    $Example = Join-Path $Root '.env.example'
    if (Test-Path $Example) {
        Copy-Item $Example $EnvFile
        Write-Warning '.env was missing; created it from .env.example. Set OPENROUTER_API_KEY in .env to enable the AI assistant.'
    } else {
        New-Item -ItemType File -Path $EnvFile | Out-Null
        Write-Warning '.env was missing; created an empty one (AI chat will be unavailable).'
    }
}

docker image inspect $Image *> $null
if ($Build -or $LASTEXITCODE -ne 0) {
    Write-Host "Building image '$Image'..."
    docker build -t $Image $Root
    if ($LASTEXITCODE -ne 0) { Fail 'docker build failed.' }
}

docker container inspect $Container *> $null
if ($LASTEXITCODE -eq 0) {
    Write-Host "Replacing existing container '$Container'..."
    docker rm -f $Container | Out-Null
}

# Optional extra CA bundle (e.g. a TLS-inspecting proxy's root CA) for outbound
# HTTPS from the container. Taken from the environment, else from .env.
$CaArgs = @()
$ExtraCa = $env:FINALLY_EXTRA_CA_CERT
if (-not $ExtraCa) {
    $line = Get-Content $EnvFile | Where-Object { $_ -match '^\s*FINALLY_EXTRA_CA_CERT=' } | Select-Object -Last 1
    if ($line) { $ExtraCa = ($line -replace '^\s*FINALLY_EXTRA_CA_CERT=', '').Trim().Trim('"') }
}
if ($ExtraCa) {
    if (Test-Path -PathType Leaf $ExtraCa) {
        $ExtraCa = (Resolve-Path $ExtraCa).Path
        $CaArgs = @('-v', "${ExtraCa}:/etc/finally/extra-ca.pem:ro", '-e', 'FINALLY_EXTRA_CA_CERT=/etc/finally/extra-ca.pem')
        Write-Host "Trusting extra CA certificate(s) from $ExtraCa"
    } else {
        Write-Warning "FINALLY_EXTRA_CA_CERT=$ExtraCa not found; ignoring."
        $CaArgs = @('-e', 'FINALLY_EXTRA_CA_CERT=')
    }
}

Write-Host "Starting container '$Container'..."
docker run -d `
    --name $Container `
    -p "${Port}:8000" `
    -v "${Volume}:/app/db" `
    --env-file $EnvFile `
    @CaArgs `
    --restart unless-stopped `
    $Image | Out-Null
if ($LASTEXITCODE -ne 0) { Fail 'docker run failed.' }

$Url = "http://localhost:$Port"
Write-Host -NoNewline 'Waiting for the app to become healthy'
$healthy = $false
for ($i = 0; $i -lt 60; $i++) {
    try {
        $resp = Invoke-WebRequest -Uri "$Url/api/health" -UseBasicParsing -TimeoutSec 2
        if ($resp.StatusCode -eq 200) { $healthy = $true; break }
    } catch { }
    $running = docker container inspect -f '{{.State.Running}}' $Container 2>$null
    if ($running -ne 'true') { break }
    Write-Host -NoNewline '.'
    Start-Sleep -Seconds 1
}
Write-Host ''

if (-not $healthy) {
    Write-Host 'The app did not become healthy. Recent logs:' -ForegroundColor Red
    docker logs --tail 50 $Container
    exit 1
}

Write-Host "FinAlly is running at $Url" -ForegroundColor Green
Write-Host "Logs: docker logs -f $Container    Stop: .\scripts\stop_windows.ps1"

if (-not $NoOpen) {
    Start-Process $Url
}
