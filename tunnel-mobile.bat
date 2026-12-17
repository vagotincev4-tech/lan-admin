@echo off
title LAN Admin - tunnel for mobile internet
echo ==========================================================
echo  LAN Admin: tunnel for access from mobile internet
echo ==========================================================
echo.
if not exist cloudflared.exe (
  echo [!] cloudflared.exe not found in this folder.
  echo.
  echo 1. Download the file:
  echo    https://github.com/cloudflare/cloudflared/releases/latest/download/cloudflared-windows-amd64.exe
  echo 2. Rename it to cloudflared.exe
  echo 3. Put it next to this tunnel-mobile.bat file.
  echo 4. Run tunnel-mobile.bat again.
  echo.
  pause
  exit /b 1
)
echo Starting tunnel...
echo.
echo [i] In a few seconds you will see a line like:
echo     https://xxxx-yyyy.trycloudflare.com
echo.
echo [i] Copy that https-address. On your phone open the LAN Admin
echo     website, press the "Server" button, paste the address, OK.
echo.
echo [i] Keep this window OPEN while you use the panel from the
echo     mobile internet. Closing this window stops the tunnel.
echo.
cloudflared.exe tunnel --url http://127.0.0.1:51338
echo.
echo Tunnel stopped.
pause
