@echo off
setlocal EnableExtensions
chcp 65001 >nul

set "HOST_NAME=com.steam.workshop_packer"
set "MANIFEST_DIR=%LOCALAPPDATA%\SteamWorkshopPacker"
set "MANIFEST_FILE=%MANIFEST_DIR%\%HOST_NAME%.json"

reg delete "HKCU\Software\Microsoft\Edge\NativeMessagingHosts\%HOST_NAME%" /f >nul 2>&1
if exist "%MANIFEST_FILE%" del /f /q "%MANIFEST_FILE%"
if exist "%MANIFEST_DIR%" rmdir "%MANIFEST_DIR%" >nul 2>&1

echo 已卸载 Windows Edge Native Messaging 配置 (%HOST_NAME%)。
if /i not "%~1"=="--no-pause" pause
exit /b 0
