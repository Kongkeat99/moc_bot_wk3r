@echo off
cd /d "%~dp0"
python -m pip install -r requirements.txt "pyinstaller>=6" streamlit || goto :fail

set "EXTRA="
findstr /i "selenium" requirements.txt >nul && set "EXTRA=%EXTRA% --collect-all selenium"
findstr /i "playwright" requirements.txt >nul || goto :build
set "EXTRA=%EXTRA% --collect-all playwright"
set "PLAYWRIGHT_BROWSERS_PATH=0"
python -m playwright install firefox || goto :fail

:build
python -m PyInstaller --noconfirm --clean --onedir --name MOC_CO_App --contents-directory "." ^
  --collect-all streamlit %EXTRA% ^
  --add-data "app.py;." --add-data "crf_flow.py;." --add-data "crf_reader.py;." ^
  --add-data "moc_bot.py;." --add-data "product_rules.py;." --add-data "crf_fields.json;." ^
  run_app.py || goto :fail

echo.
echo Done. Run dist\MOC_CO_App\MOC_CO_App.exe
pause
exit /b 0

:fail
echo.
echo Build failed. Copy the error above.
pause
exit /b 1
