@echo off
REM Builds dist\Quill.exe  (run from this folder on Windows)
pip install -r requirements.txt pyinstaller || goto :err
pyinstaller --noconfirm --clean --onefile --windowed ^
  --name Quill --icon quill.ico --add-data "quill.ico;." -p core\src main.py || goto :err
echo.
echo Done: dist\Quill.exe
goto :eof
:err
echo Build failed.
exit /b 1
