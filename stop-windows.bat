@echo off
cd /d "%~dp0"

echo media-hook ve media-panel kapatiliyor...
powershell -NoProfile -Command "Get-CimInstance Win32_Process | Where-Object { $_.CommandLine -match 'media-hook\.py|media-panel\.py' } | ForEach-Object { Stop-Process -Id $_.ProcessId -Force }"

echo Docker containerlar durduruluyor...
docker compose stop

echo Tum servisler durduruldu.
pause
