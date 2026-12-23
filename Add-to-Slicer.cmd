@echo off
setlocal EnableExtensions DisableDelayedExpansion
if not exist "%~dp0Start-MedAnnotator.cmd" (
  echo Extract the entire MedAnnotator ZIP first.
  pause
  exit /b 2
)
"%~dp0Start-MedAnnotator.cmd" --add "%~1"
