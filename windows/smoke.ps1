$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot)
$dest = Join-Path $PWD 'portable/中文 解压'
python -m zipfile -e portable/Zhiye-Windows-x64-v39.1.zip "$dest"
if ($LASTEXITCODE) { throw 'Extraction failed' }
$test = Join-Path $PWD 'portable/smoke'
New-Item -ItemType Directory $test -Force | Out-Null
# Run outside the repository without the runner's Python or Node on PATH.
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
$env:PYTHONPATH = ''
$env:PYTHONHOME = ''
$p = Start-Process "$dest/Zhiye/Zhiye.exe" -WorkingDirectory "$env:TEMP" -ArgumentList "--smoke `"$test`"" -PassThru
try {
    if (-not $p.WaitForExit(150000)) { throw 'Timed out' }
    if ($p.ExitCode -ne 0) { throw "Failed with $($p.ExitCode)" }
    $text = Get-Content "$test/smoke.log" -Raw
    if ($text -notlike '*PASS MCP*') { throw 'Missing UI completion' }
    $server = [int]([regex]::Match($text,'PID (\d+)').Groups[1].Value)
    if (!$server -or (Get-Process -Id $server -ErrorAction SilentlyContinue)) { throw 'Server did not exit' }
    'PASS no backend after close' | Add-Content "$test/smoke.log" -Encoding utf8
} finally {
    if (!$p.HasExited) { $p.Kill() }
    Get-Content "$test/*.log" -Encoding utf8 -ErrorAction SilentlyContinue
}
