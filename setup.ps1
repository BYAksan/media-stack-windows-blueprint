# Media Stack Windows Ilk Kurulum Betigi (PowerShell)
$ErrorActionPreference = "Stop"
Set-Location -Path $PSScriptRoot

if (-not (Test-Path ".env")) {
    Copy-Item ".env.example" ".env"
    Write-Host "[OK] .env dosyasi olusturuldu (.env.example kopyalandi)." -ForegroundColor Green
    Write-Host "[!] .env icindeki TRANSMISSION_PASS, APPDATA_ROOT ve DATA_ROOT degerlerini kontrol et." -ForegroundColor Yellow
}

# .env oku
$envMap = @{}
Get-Content ".env" | ForEach-Object {
    $line = $_.Trim()
    if ($line -and -not $line.StartsWith("#") -and $line.Contains("=")) {
        $parts = $line.Split("=", 2)
        $envMap[$parts[0].Trim()] = $parts[1].Trim().Trim('"').Trim("'")
    }
}

$appData = if ($envMap["APPDATA_ROOT"]) { $envMap["APPDATA_ROOT"] } else { Join-Path $PSScriptRoot "AppData" }
$dataRoot = if ($envMap["DATA_ROOT"]) { $envMap["DATA_ROOT"] } else { Join-Path $PSScriptRoot "Data" }

$dirs = @(
    "$appData/jellyfin/config",
    "$appData/seerr/config",
    "$appData/prowlarr/config",
    "$appData/transmission/config",
    "$appData/radarr/config",
    "$appData/sonarr/config",
    "$appData/bazarr/config",
    "$dataRoot/Vault/movies",
    "$dataRoot/Vault/series",
    "$dataRoot/Downloads/incomplete",
    "$dataRoot/Downloads/complete/radarr",
    "$dataRoot/Downloads/complete/tv-sonarr",
    "$dataRoot/Downloads/watch",
    "$PSScriptRoot/logs"
)

foreach ($d in $dirs) {
    $winPath = $d -replace '/', '\'
    if (-not (Test-Path $winPath)) {
        New-Item -ItemType Directory -Force -Path $winPath | Out-Null
    }
}
Write-Host "[OK] Klasor yapisi hazir: $appData ve $dataRoot" -ForegroundColor Green

# Docker kontrolu
if (-not (Get-Command docker -ErrorAction SilentlyContinue)) {
    Write-Host "[HATA] Docker bulunamadi. Docker Desktop (WSL2) kurup tekrar calistir." -ForegroundColor Red
    exit 1
}

# Python kontrolu
$py = if (Get-Command python -ErrorAction SilentlyContinue) { "python" } elseif (Get-Command py -ErrorAction SilentlyContinue) { "py" } else { $null }
if (-not $py) {
    Write-Host "[HATA] Python 3 bulunamadi. python.org veya Microsoft Store uzerinden kur." -ForegroundColor Red
    exit 1
}

Write-Host "[OK] Docker ve Python hazir. Containerlar indiriliyor ve baslatiliyor..." -ForegroundColor Cyan
docker compose up -d

Write-Host ""
Write-Host "Kurulum tamam! Simdi 'start-windows.bat' calistirarak media-hook ve paneli acabilirsin." -ForegroundColor Green
Write-Host "Panel:    http://localhost:5100" -ForegroundColor Cyan
Write-Host "Seerr:    http://localhost:5055" -ForegroundColor Cyan
Write-Host "Jellyfin: http://localhost:8096" -ForegroundColor Cyan
