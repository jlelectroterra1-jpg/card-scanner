@echo off
title Use the web app anywhere
set "TS=%ProgramFiles%\Tailscale\tailscale.exe"
if not exist "%TS%" (
  echo.
  echo   Tailscale is not on this PC yet.
  echo   Its download page opens now. Install it, sign in, then double-click this file again.
  echo.
  start "" https://tailscale.com/download/windows
  pause
  exit /b
)
net session >nul 2>&1
if errorlevel 1 (
  powershell -NoProfile -Command "Start-Process -Verb RunAs -FilePath '%~f0'"
  exit /b
)
echo.
echo   Making your private address. Only devices signed in to your Tailscale can reach it.
echo   If a link appears below, open it and press Enable.
echo.
"%TS%" serve --bg 8770
echo.
if errorlevel 1 (echo   That did not work. The lines above say why.) else (echo   Done. In the web app on this PC, press "On my phone".)
echo.
pause
