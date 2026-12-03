@echo off
rem Put "EcoLogger" (PC app in its own window) and "EcoLogger Analysis" on the desktop. Run again after moving the repository or reinstalling Python.
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
python "%~dp0desktop_icons.py"
echo.
pause
