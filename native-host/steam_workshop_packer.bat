@echo off
where py >nul 2>&1
if %errorlevel%==0 (
  py -3 -u "%~dp0steam_workshop_packer.py" %*
) else (
  python -u "%~dp0steam_workshop_packer.py" %*
)
