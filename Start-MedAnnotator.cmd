@echo off
setlocal EnableExtensions DisableDelayedExpansion
rem Launch a portable copy by default. Only Add-to-Slicer requests registration.
set "MA_ROOT=%~dp0."
set "MA_MODE=start"
set "MA_INPUT=%~1"
set "MA_PIN="
if /i "%~1"=="--check"  set "MA_MODE=check"
if /i "%~1"=="--locate" set "MA_MODE=locate"
if /i "%~1"=="--choose" set "MA_MODE=choose"
if /i "%~1"=="--add"    set "MA_MODE=add"
if not "%MA_MODE%"=="start" set "MA_INPUT=%~2"
if "%MA_MODE%"=="locate" goto find
if not exist "%~dp0MedAnnotator\MedAnnotator.py" goto incomplete
if not exist "%~dp0MedAnnotator\MedAnnotatorLib\__init__.py" goto incomplete
if not exist "%~dp0tools\start.py" goto incomplete
if "%MA_MODE%"=="check" if not exist "%~dp0tools\verify_install.py" goto incomplete

:find
rem One built-in Windows PowerShell command, no policy changes or downloaded code.
rem Paths are passed as data. Shortcut arguments are never run.
rem Keep this static command below cmd.exe's 8191-character logical line limit.
set "MA_PS=%SystemRoot%\System32\WindowsPowerShell\v1.0\powershell.exe"
if not exist "%MA_PS%" goto basic
"%MA_PS%" -NoLogo -NoProfile -NonInteractive -STA -Command ^
 "$ErrorActionPreference='Stop'; $mode=$env:MA_MODE; $root=$env:MA_ROOT;" ^
 "function Resolve-Slicer($p) {" ^
 "  try {" ^
 "    if (!$p) {return}; $p=([string]$p).Trim().Trim([char]34);" ^
 "    if ($p -notmatch '^[a-z]:[\\/]') {return};" ^
 "    if ($p.EndsWith('.lnk',[StringComparison]::OrdinalIgnoreCase)) {" ^
 "      if (![IO.File]::Exists($p)) {return};" ^
 "      if (!$script:shell) {$script:shell=New-Object -ComObject WScript.Shell};" ^
 "      $p=$script:shell.CreateShortcut($p).TargetPath;" ^
 "    };" ^
 "    if ($p -notmatch '^[a-z]:[\\/]' -or [IO.Path]::GetFileName($p) -ne 'Slicer.exe') {return};" ^
 "    $p=[IO.Path]::GetFullPath($p); $dir=[IO.Path]::GetDirectoryName($p);" ^
 "    if ([IO.File]::Exists($p) -and [IO.File]::Exists($dir+'\bin\SlicerApp-real.exe') -and [IO.File]::Exists($dir+'\bin\SlicerLauncherSettings.ini')) {return $p}" ^
 "  } catch {}" ^
 "};" ^
 "function Find-Slicer {" ^
 "  $key='Microsoft\Windows\CurrentVersion';" ^
 "  foreach ($h in 'HKLM:\SOFTWARE','HKCU:\SOFTWARE','HKLM:\SOFTWARE\WOW6432Node','HKCU:\SOFTWARE\WOW6432Node') {" ^
 "    $base=$h+'\'+$key;" ^
 "    $app=Get-ItemProperty -LiteralPath ($base+'\App Paths\Slicer.exe') -ErrorAction SilentlyContinue;" ^
 "    Resolve-Slicer $app.'(default)';" ^
 "    foreach ($r in (Get-ItemProperty -Path ($base+'\Uninstall\*') -ErrorAction SilentlyContinue)) {" ^
 "      if ($r.DisplayName -notmatch '^(3D )?Slicer(\s|$)') {continue};" ^
 "      Resolve-Slicer ($r.DisplayIcon -replace ',\s*-?\d+\s*$','');" ^
 "      if ($r.InstallLocation) {Resolve-Slicer ($r.InstallLocation.Trim([char]34)+'\Slicer.exe')};" ^
 "      if ($r.UninstallString -match '^.?(?<dir>[a-z]:\\.+)\\Uninstall\.exe\b') {Resolve-Slicer ($Matches.dir+'\Slicer.exe')}" ^
 "    }" ^
 "  };" ^
 "  foreach ($d in $env:ProgramData,$env:LOCALAPPDATA,$env:ProgramFiles,$env:ProgramW6432) {" ^
 "    if (!$d) {continue};" ^
 "    foreach ($sub in '\slicer.org','\NA-MIC','') {" ^
 "      foreach ($f in (Get-ChildItem -LiteralPath ($d+$sub) -Filter '*Slicer*' -Directory -ErrorAction SilentlyContinue)) {Resolve-Slicer ($f.FullName+'\Slicer.exe')}" ^
 "    }" ^
 "  };" ^
 "  foreach ($d in ($env:Path -split ';')) {Resolve-Slicer ($d.Trim([char]34)+'\Slicer.exe')};" ^
 "  foreach ($kind in 'DesktopDirectory','CommonDesktopDirectory','Programs','CommonPrograms') {" ^
 "    $d=[Environment]::GetFolderPath($kind); if (!$d -or $d -notmatch '^[a-z]:\\') {continue};" ^
 "    $dirs=@($d); if ($kind -like '*Programs') {" ^
 "      $dirs+=@(Get-ChildItem -LiteralPath $d -Directory -Filter '*Slicer*' -ErrorAction SilentlyContinue | ForEach-Object {$_.FullName})" ^
 "    };" ^
 "    foreach ($dir in $dirs) {" ^
 "      foreach ($f in (Get-ChildItem -LiteralPath $dir -Filter '*Slicer*.lnk' -File -ErrorAction SilentlyContinue)) {Resolve-Slicer $f.FullName}" ^
 "    }" ^
 "  }" ^
 "};" ^
 "function Get-Version($p) {" ^
 "  if ($p -match 'slicer[ -]+(\d+\.\d+(?:\.\d+)?)[^\\]*\\Slicer\.exe$') {return [version]$Matches[1]};" ^
 "  $lib=[IO.Path]::GetDirectoryName($p)+'\lib';" ^
 "  foreach ($d in (Get-ChildItem -LiteralPath $lib -Filter 'Slicer-*' -Directory -ErrorAction SilentlyContinue)) {if ($d.Name -match '^Slicer-(\d+\.\d+)$') {return [version]$Matches[1]}};" ^
 "  return [version]'0.0'" ^
 "};" ^
 "$exe=Resolve-Slicer $env:MA_INPUT; if ($exe) {$env:MA_PIN='1'};" ^
 "if (!$env:MA_INPUT -and $mode -ne 'choose') {" ^
 "  $exe=Resolve-Slicer $env:SLICER_EXECUTABLE;" ^
 "  if (!$exe) {try {$exe=Resolve-Slicer ([IO.File]::ReadAllText($env:LOCALAPPDATA+'\MedAnnotator\slicer-path.txt'))} catch {}};" ^
 "  if (!$exe) {" ^
 "    $exe=Find-Slicer | Sort-Object -Unique | Sort-Object -Descending -Property {((Get-Version $_).Minor -band 1) -eq 0},{Get-Version $_} | Select-Object -First 1" ^
 "  }" ^
 "};" ^
 "if ($mode -eq 'locate' -or $mode -eq 'check') {" ^
 "  if (!$exe) {Write-Host '3D Slicer not found.'; exit 20}; Write-Host $exe; if ($mode -eq 'locate') {exit 0}" ^
 "};" ^
 "if (!$exe) {" ^
 "  $title='Choose the 3D Slicer shortcut or Slicer.exe'; $hint='Select Slicer.exe in the 3D Slicer folder.';" ^
 "  if ((Get-UICulture).TwoLetterISOLanguageName -eq 'zh') {" ^
 "    try {$zh=Get-Content -LiteralPath ($root+'\tools\launcher.zh-CN.json') -Raw -Encoding UTF8 | ConvertFrom-Json; $title=$zh.choose; $hint=$zh.retry} catch {}" ^
 "  };" ^
 "  Add-Type -AssemblyName System.Windows.Forms; $dlg=New-Object Windows.Forms.OpenFileDialog;" ^
 "  $dlg.Title='MedAnnotator - '+$title; $dlg.Filter='3D Slicer (Slicer.exe, *.lnk)|Slicer.exe;*.lnk';" ^
 "  $dlg.InitialDirectory=[Environment]::GetFolderPath('DesktopDirectory'); $dlg.DereferenceLinks=$false;" ^
 "  while (!$exe) {" ^
 "    if ($dlg.ShowDialog() -ne 'OK') {exit 0}; $exe=Resolve-Slicer $dlg.FileName;" ^
 "    if (!$exe) {[void][Windows.Forms.MessageBox]::Show($hint,'MedAnnotator')}" ^
 "  }; $env:MA_PIN='1'; $dlg.Dispose()" ^
 "};" ^
 "$a='--additional-module-paths MedAnnotator --python-script tools/';" ^
 "try {" ^
 "  if ($mode -eq 'check') {" ^
 "    $p=Start-Process -FilePath $exe -WorkingDirectory $root -ArgumentList ('--testing --no-splash --disable-settings --ignore-slicerrc '+$a+'verify_install.py') -WindowStyle Hidden -Wait -PassThru;" ^
 "    if ($p.ExitCode -ne 0) {exit 21}" ^
 "  } else {Start-Process -FilePath $exe -WorkingDirectory $root -ArgumentList ($a+'start.py')}" ^
 "} catch {Write-Host $_.Exception.Message; exit 22}; exit 0"
set "MA_RC=%ERRORLEVEL%"
if "%MA_RC%"=="0" exit /b 0
if "%MA_RC%"=="20" exit /b 1
if "%MA_RC%"=="21" exit /b 1
if "%MA_RC%"=="22" goto failure

:basic
rem Restricted computers: keep the original direct drag/drop and folder search.
set "MA_EXE="
if defined MA_INPUT goto explicit
if "%MA_MODE%"=="choose" goto failure
if defined SLICER_EXECUTABLE for %%F in ("%SLICER_EXECUTABLE%") do if /i "%%~nxF"=="Slicer.exe" if exist "%%~fF" if exist "%%~dpFbin\SlicerApp-real.exe" if exist "%%~dpFbin\SlicerLauncherSettings.ini" set "MA_EXE=%%~fF"
if defined MA_EXE goto basic_launch
for %%V in (5.12.4 5.10.0 5.*) do for %%D in ("%ProgramData%\slicer.org" "%LocalAppData%\slicer.org" "%LocalAppData%\NA-MIC" "%ProgramFiles%\slicer.org" "%ProgramFiles%") do (
  for /d %%S in ("%%~D\3D Slicer %%V" "%%~D\Slicer %%V") do if exist "%%~S\Slicer.exe" if exist "%%~S\bin\SlicerApp-real.exe" if exist "%%~S\bin\SlicerLauncherSettings.ini" (
    set "MA_EXE=%%~S\Slicer.exe"
    goto basic_launch
  )
)
goto failure
:explicit
for %%F in ("%MA_INPUT%") do if /i "%%~nxF"=="Slicer.exe" if exist "%%~fF" if exist "%%~dpFbin\SlicerApp-real.exe" if exist "%%~dpFbin\SlicerLauncherSettings.ini" set "MA_EXE=%%~fF"
if not defined MA_EXE goto failure
:basic_launch
if "%MA_MODE%"=="locate" goto report
if "%MA_MODE%"=="check" goto check
start "" /D "%MA_ROOT%" "%MA_EXE%" --additional-module-paths MedAnnotator --python-script tools/start.py
exit /b %ERRORLEVEL%
:report
echo "%MA_EXE%"
exit /b 0
:check
start "" /wait /D "%MA_ROOT%" "%MA_EXE%" --testing --no-splash --disable-settings --ignore-slicerrc --additional-module-paths MedAnnotator --python-script tools/verify_install.py
exit /b %ERRORLEVEL%
:failure
echo Cannot open 3D Slicer. Drag the actual Slicer.exe onto this CMD.
echo Or open Slicer first and drop MedAnnotator\MedAnnotator.py into its window.
if "%MA_MODE%"=="locate" exit /b 1
if not "%MA_MODE%"=="check" pause
exit /b 1
:incomplete
echo Extract the entire MedAnnotator ZIP before running this file.
if not "%MA_MODE%"=="check" pause
exit /b 2
