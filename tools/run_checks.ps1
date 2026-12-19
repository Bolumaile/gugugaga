param(
    [string]$Python,
    [ValidateSet('quick', 'full')][string]$Group = 'quick',
    [string]$Output,
    [double]$Timeout = 180
)
$projectRoot = Split-Path -Parent $PSScriptRoot
if (-not $Python) {
    $Python = Join-Path $projectRoot '.venv\Scripts\python.exe'
    if (-not (Test-Path -LiteralPath $Python)) {
        $Python = Join-Path $env:USERPROFILE '.workbuddy\binaries\python\envs\doro\Scripts\python.exe'
    }
}
if (-not (Test-Path -LiteralPath $Python)) { throw 'Project Python not found. Run setup.bat.' }
$runnerArgs = @((Join-Path $PSScriptRoot 'check_runner.py'), '--group', $Group, '--timeout', $Timeout)
if ($Output) { $runnerArgs += @('--output', $Output) }
& $Python @runnerArgs
exit $LASTEXITCODE
