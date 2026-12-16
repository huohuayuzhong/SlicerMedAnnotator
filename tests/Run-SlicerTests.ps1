param(
    [string]$Slicer = "$env:ProgramData\slicer.org\3D Slicer 5.12.4\Slicer.exe",
    [switch]$Headless
)
$ErrorActionPreference = 'Stop'
$root = Split-Path -Parent $PSScriptRoot
if (-not (Test-Path -LiteralPath $Slicer -PathType Leaf)) {
    throw 'Pass -Slicer with the absolute path to Slicer.exe.'
}
$arguments = @('--testing','--no-splash','--disable-settings','--ignore-slicerrc')
if ($Headless) { $arguments += '--no-main-window' }
# Slicer 5.10's native launcher on Windows needs ASCII command-line arguments.
# Resolve these relative to the isolated working directory below.
$arguments += @('--additional-module-paths','../../MedAnnotator',
                '--python-script','../../tests/run_slicer.py')
$work = Join-Path $root '.work'
[void][System.IO.Directory]::CreateDirectory($work)
$log = Join-Path $work 'slicer-results.txt'
$started = Get-Date
# CTK sometimes keeps its relative tag cache locked until Slicer exits.
# Only remove the two generated databases in this run's fresh directory.
$scratch = Join-Path $work ('slicer-qa-' + [Guid]::NewGuid().ToString('N'))
$run = New-Item -Path $scratch -ItemType Directory -ErrorAction Stop
try {
    $process = Start-Process -FilePath $Slicer -ArgumentList $arguments -WindowStyle Hidden -WorkingDirectory $run.FullName -PassThru -Wait
} finally {
    foreach ($name in @('ctkDICOM.sql','ctkDICOMTagCache.sql')) {
        $file = Join-Path $run.FullName $name
        if (Test-Path -LiteralPath $file -PathType Leaf) { Remove-Item -LiteralPath $file }
    }
    if (-not (Get-ChildItem -LiteralPath $run.FullName -Force)) { [System.IO.Directory]::Delete($run.FullName) }
}
if (-not (Test-Path -LiteralPath $log) -or (Get-Item -LiteralPath $log).LastWriteTime -lt $started) {
    throw 'Slicer produced no fresh test log.'
}
Get-Content -LiteralPath $log -Encoding UTF8
if ($process.ExitCode -ne 0 -or (Get-Content -LiteralPath $log -Tail 1) -ne 'EXIT 0') {
    throw 'Slicer tests failed.'
}
