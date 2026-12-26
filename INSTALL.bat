@echo off
cd /d "%~dp0"
echo Installing 24/7 Live Creator requirements...
python -m pip install -U "yt-dlp[default]" pywebview
if not exist "%~dp0tools\ffmpeg\bin\ffmpeg.exe" (
  echo Downloading FFmpeg...
  powershell -NoProfile -ExecutionPolicy Bypass -Command ^
    "$tools='%~dp0tools'; New-Item -ItemType Directory -Force -Path $tools | Out-Null; $zip=Join-Path $tools 'ffmpeg.zip'; Invoke-WebRequest -Uri 'https://www.gyan.dev/ffmpeg/builds/ffmpeg-release-essentials.zip' -OutFile $zip; Expand-Archive -Path $zip -DestinationPath $tools -Force; $src=Get-ChildItem $tools -Directory | Where-Object { $_.Name -like 'ffmpeg-*' } | Select-Object -First 1; if ($src) { if (Test-Path (Join-Path $tools 'ffmpeg')) { Remove-Item (Join-Path $tools 'ffmpeg') -Recurse -Force }; Rename-Item $src.FullName 'ffmpeg' }; Remove-Item $zip -Force"
)
if exist "%~dp0tools\ffmpeg\bin\ffmpeg.exe" (
  echo FFmpeg ready.
) else (
  echo FFmpeg install failed.
  pause
  exit /b 1
)
python -c "from engine import install_startup_task, migrate_config; migrate_config(); install_startup_task()"
echo.
echo Install finished. Double-click OPEN LIVE.bat
pause
