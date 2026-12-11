@echo off
rem SP-12-3: play the DASH warning sound once from the monitor speaker (HDMI), about 10 s, volume 0.3.
rem Counts 3 seconds before it plays. Finds the UNO Q by USB, then tethering (ssh unoq). --adb: USB only.
chcp 65001 >nul
set PYTHONIOENCODING=utf-8
python "%~dp0dash_check.py" --sound warn --volume 0.3 %*
echo.
pause
