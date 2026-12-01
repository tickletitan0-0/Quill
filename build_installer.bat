@echo off
REM Builds Output\Quill-Setup.exe  (needs Python + Inno Setup 6 or 7: https://jrsoftware.org/isdl.php)
call build_exe.bat || goto :err
set ISCC=
for %%V in (7 6) do (
  for %%D in ("%ProgramFiles%" "%ProgramFiles(x86)%" "%LOCALAPPDATA%\Programs") do (
    if not defined ISCC if exist "%%~D\Inno Setup %%V\ISCC.exe" set "ISCC=%%~D\Inno Setup %%V\ISCC.exe"
  )
)
if not defined ISCC (
  echo Inno Setup not found - install it, or open installer.iss in its compiler.
  goto :err
)
echo Using %ISCC%
"%ISCC%" installer.iss || goto :err
echo.
echo Done: Output\Quill-Setup.exe
goto :eof
:err
echo Build failed.
exit /b 1
