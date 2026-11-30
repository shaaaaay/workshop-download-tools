@echo off
setlocal EnableExtensions
chcp 65001 >nul

set "HOST_NAME=com.steam.workshop_packer"
set "EXT_ID=dcacdikhdhdgjpbgpfikeecinkmkcebb"
set "NO_PAUSE="

if /i "%~1"=="--no-pause" (
  set "NO_PAUSE=1"
) else if not "%~1"=="" (
  set "EXT_ID=%~1"
)
if /i "%~2"=="--no-pause" set "NO_PAUSE=1"

set "SCRIPT_DIR=%~dp0"
if "%SCRIPT_DIR:~-1%"=="\" set "SCRIPT_DIR=%SCRIPT_DIR:~0,-1%"

set "HOST_EXE=%SCRIPT_DIR%\steam_workshop_packer.exe"
set "HOST_BAT=%SCRIPT_DIR%\steam_workshop_packer.bat"
set "HOST_PY=%SCRIPT_DIR%\steam_workshop_packer.py"

if exist "%HOST_EXE%" (
  set "HOST_TARGET=%HOST_EXE%"
) else (
  if not exist "%HOST_BAT%" (
    echo [错误] 未找到 "%HOST_BAT%"
    goto :fail
  )
  if not exist "%HOST_PY%" (
    echo [错误] 未找到 "%HOST_PY%"
    goto :fail
  )
  where py >nul 2>&1 || where python >nul 2>&1
  if errorlevel 1 (
    echo [错误] 未检测到 Python 3，且未找到独立编译的 steam_workshop_packer.exe。
    echo 请先安装 Python 3（https://www.python.org/downloads/windows/ 或 winget install Python.Python.3.12），
    echo 或在有 Python 的机器上运行 build_win64_exe.bat 生成独立 exe。
    goto :fail
  )
  set "HOST_TARGET=%HOST_BAT%"
)

set "MANIFEST_DIR=%LOCALAPPDATA%\SteamWorkshopPacker"
if not exist "%MANIFEST_DIR%" mkdir "%MANIFEST_DIR%"
set "MANIFEST_FILE=%MANIFEST_DIR%\%HOST_NAME%.json"

powershell -NoProfile -ExecutionPolicy Bypass -Command ^
  "$obj = [ordered]@{ name = $env:HOST_NAME; description = 'Steam Workshop Local Packer Native Messaging Host'; path = $env:HOST_TARGET; type = 'stdio'; allowed_origins = @('chrome-extension://' + $env:EXT_ID + '/') };" ^
  "$json = $obj | ConvertTo-Json -Depth 4;" ^
  "[System.IO.File]::WriteAllText($env:MANIFEST_FILE, $json + \"`r`n\", [System.Text.UTF8Encoding]::new($false))"

if errorlevel 1 (
  echo [错误] 写入 Native Messaging 配置文件失败。
  goto :fail
)

reg add "HKCU\Software\Microsoft\Edge\NativeMessagingHosts\%HOST_NAME%" /ve /t REG_SZ /d "%MANIFEST_FILE%" /f >nul
if errorlevel 1 (
  echo [错误] 写入 Edge 注册表项失败。
  goto :fail
)

echo.
echo [完成] Windows 64 位 Edge Native Messaging 助手已注册成功！
echo 扩展 ID      : %EXT_ID%
echo 配置文件     : %MANIFEST_FILE%
echo 本地助手目标 : %HOST_TARGET%

if exist "%ProgramFiles%\7-Zip\7z.exe" (
  echo 7Z 支持      : 已检测到 7-Zip ^(64 位^)，支持 ZIP 与 7Z 格式。
) else (
  where 7z >nul 2>&1
  if not errorlevel 1 (
    echo 7Z 支持      : 已检测到系统 7z 命令，支持 ZIP 与 7Z 格式。
  ) else (
    echo 提示         : 未检测到 7-Zip，默认支持 ZIP 格式；如需 7Z 格式可安装 7-Zip ^(winget install 7zip.7zip^)。
  )
)

echo.
echo 请打开 Edge 进入 edge://extensions 加载 extension 目录（或刷新扩展）即可使用。
if not defined NO_PAUSE pause
exit /b 0

:fail
echo.
if not defined NO_PAUSE pause
exit /b 1
