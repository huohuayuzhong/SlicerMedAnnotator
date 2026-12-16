@echo off
setlocal EnableExtensions DisableDelayedExpansion
set "MA_SLICER=%SLICER_EXECUTABLE%"
set "MA_CHECK="
if /i "%~1"=="--check" set "MA_CHECK=1"
if not defined MA_CHECK if not "%~1"=="" set "MA_SLICER=%~1"
if exist "%MA_SLICER%" goto launch
for %%B in ("%ProgramData%\slicer.org" "%LocalAppData%\slicer.org" "%ProgramFiles%\slicer.org" "%ProgramFiles%") do (
  if exist "%%~B\3D Slicer 5.12.4\Slicer.exe" (
    set "MA_SLICER=%%~B\3D Slicer 5.12.4\Slicer.exe"
    goto launch
  )
)
for %%B in ("%ProgramData%\slicer.org" "%LocalAppData%\slicer.org" "%ProgramFiles%\slicer.org" "%ProgramFiles%") do (
  if exist "%%~B\3D Slicer 5.10.0\Slicer.exe" (
    set "MA_SLICER=%%~B\3D Slicer 5.10.0\Slicer.exe"
    goto launch
  )
)
for %%B in ("%ProgramData%\slicer.org" "%LocalAppData%\slicer.org" "%ProgramFiles%\slicer.org" "%ProgramFiles%") do (
  for /d %%S in ("%%~B\3D Slicer 5.*") do if exist "%%~S\Slicer.exe" set "MA_SLICER=%%~S\Slicer.exe"
)
if exist "%MA_SLICER%" goto launch
echo 3D Slicer was not found. Drag Slicer.exe onto this launcher
echo or set SLICER_EXECUTABLE to the full path of Slicer.exe.
if not defined MA_CHECK pause
exit /b 1
:launch
if not exist "%~dp0MedAnnotator\MedAnnotator.py" (
  echo Extract the entire ZIP before starting MedAnnotator.
  if not defined MA_CHECK pause
  exit /b 2
)
rem Keep all Slicer command-line arguments ASCII. On Windows 5.10.0 the
rem native launcher can exit before main() when given a Unicode path.
if defined MA_CHECK goto check
start "" /D "%~dp0." "%MA_SLICER%" --additional-module-paths MedAnnotator --python-script tools/start.py
exit /b %ERRORLEVEL%
:check
start "" /wait /D "%~dp0." "%MA_SLICER%" --testing --no-splash --disable-settings --ignore-slicerrc --additional-module-paths MedAnnotator --python-script tools/verify_install.py
exit /b %ERRORLEVEL%
