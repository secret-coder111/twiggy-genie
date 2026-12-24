@echo off
setlocal
cd /d "%~dp0"
if not exist ".venv\Scripts\python.exe" (
    py -3 -m venv .venv || goto failed
    ".venv\Scripts\python.exe" -m pip install -r requirements.txt || goto failed
)
if not exist "data\restaurants.json" (
    if exist "%USERPROFILE%\Downloads\1797832421911-twiggy_genie_v1.zip" (
        ".venv\Scripts\python.exe" seed.py "%USERPROFILE%\Downloads\1797832421911-twiggy_genie_v1.zip" || goto failed
    ) else (
        ".venv\Scripts\python.exe" seed.py || goto failed
    )
)
".venv\Scripts\python.exe" demo.py || goto failed
exit /b 0
:failed
echo Could not launch Twiggy. See the setup section in README.md.
pause
exit /b 1
