@echo off
setlocal EnableExtensions
chcp 65001 >nul

set "SCRIPT_DIR=%~dp0"
if "%SCRIPT_DIR:~-1%"=="\" set "SCRIPT_DIR=%SCRIPT_DIR:~0,-1%"

where py >nul 2>&1
if %errorlevel%==0 (
  set "PY_CMD=py -3"
) else (
  where python >nul 2>&1
  if errorlevel 1 (
    echo [错误] 未检测到 Python 3，无法打包独立 exe。
    pause
    exit /b 1
  )
  set "PY_CMD=python"
)

%PY_CMD% -m PyInstaller --version >nul 2>&1
if errorlevel 1 (
  echo 正在安装 PyInstaller...
  %PY_CMD% -m pip install --upgrade pyinstaller
  if errorlevel 1 (
    echo [错误] PyInstaller 安装失败。
    pause
    exit /b 1
  )
)

echo 正在打包 Windows 64 位独立可执行文件...
pushd "%SCRIPT_DIR%"
%PY_CMD% -m PyInstaller --noconfirm --onefile --noconsole --name steam_workshop_packer steam_workshop_packer.py
if errorlevel 1 (
  popd
  echo [错误] 打包失败。
  pause
  exit /b 1
)

copy /y "dist\steam_workshop_packer.exe" "%SCRIPT_DIR%\steam_workshop_packer.exe" >nul
popd

echo.
echo [完成] 已生成: %SCRIPT_DIR%\steam_workshop_packer.exe
echo 现在可以直接双击 install_win64.bat 注册，目标电脑无需安装 Python。
pause
exit /b 0
