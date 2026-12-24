@echo off
cd /d "%~dp0"

if not exist ".env" (
    echo [HATA] .env dosyasi yok. Once setup.ps1 calistirin.
    pause
    exit /b 1
)

echo [1/3] Docker containerlar baslatiliyor (Jellyfin ve Seerr)...
docker compose up -d jellyfin seerr

echo [2/3] media-hook baslatiliyor (port 5099)...
start "media-hook" /min python scripts\media-hook.py

echo [3/3] Media Stack Panel baslatiliyor (port 5100)...
start "media-panel" /min python scripts\media-panel.py

echo.
echo Hazir!
echo   Panel:    http://localhost:5100
echo   Seerr:    http://localhost:5055
echo   Jellyfin: http://localhost:8096
timeout /t 3 >nul
