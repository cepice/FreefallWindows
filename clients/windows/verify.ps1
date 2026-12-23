# On a disposable Windows CI runner only. Never operate on a user's installed copy.
$ErrorActionPreference = 'Stop'
function Invoke-CheckedProgram($File, $Arguments) {
    $process = Start-Process -FilePath $File -ArgumentList $Arguments -Wait -PassThru
    if ($process.ExitCode -ne 0) { throw "$File exited with $($process.ExitCode)" }
}
$dir = Join-Path $env:RUNNER_TEMP ("Freefall smoke " + [guid]::NewGuid())
Invoke-CheckedProgram 'dist\FreefallPreview-x64.exe' "/VERYSILENT /SUPPRESSMSGBOXES /NORESTART /DIR=`"$dir`""
try {
    Invoke-CheckedProgram "$dir\whisper\whisper-cli.exe" '--help'
    python -c "import asyncio,sys,tempfile; from freefall.point.windows_runtime import Runtime; d=tempfile.TemporaryDirectory(); asyncio.run(Runtime(sys.argv[1],d.name).check()); d.cleanup()" "$dir\dexter"
    if ($LASTEXITCODE -ne 0) { throw "Dexter setup failed" }
    python clients/windows/voice_check.py "$dir\whisper\whisper-cli.exe"
    if ($LASTEXITCODE -ne 0) { throw 'Czech speech verification failed' }
    Invoke-CheckedProgram "$dir\Freefall.exe" '--smoke'
} catch {
    $log = Join-Path $env:TEMP "freefall-smoke.log"
    if (Test-Path $log) { Get-Content $log }
    throw
} finally {
    Invoke-CheckedProgram "$dir\unins000.exe" '/VERYSILENT /SUPPRESSMSGBOXES /NORESTART'
}
if (Test-Path $dir) { throw "Files remain under $dir" }
