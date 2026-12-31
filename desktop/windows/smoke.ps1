param([switch]$Models)
$ErrorActionPreference = 'Stop'
Set-Location (Split-Path (Split-Path $PSScriptRoot))
$dest = Join-Path $PWD 'portable/中文 解压'
if (!$Models) {
python -m zipfile -e portable/Zhiye-Windows-x64-v40.0.zip "$dest"
if ($LASTEXITCODE) { throw 'Extraction failed' }
}
$mode = ''
$test = Join-Path $PWD 'portable/smoke'
if ($Models) {
    $test = Join-Path $PWD 'portable/smoke-models'
    $env:KB_DEVICE = 'cpu'
    $mode = ' --local'
}

New-Item -ItemType Directory $test -Force | Out-Null
if ($Models) {
    $env:LOCALAPPDATA = $test.Substring(0,$test.LastIndexOf('\'))
    & "$dest/Zhiye/Install-Models.cmd" --ci
    if ($LASTEXITCODE) { throw "Model setup failed" }
    Move-Item "$env:LOCALAPPDATA/ZhiyeFull/models" "$test/models"
}
# Run outside the repository without the runner's Python or Node on PATH.
$env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
$env:PYTHONPATH = ''
$env:PYTHONHOME = ''
foreach ($iteration in @(1,2)) {
$p = Start-Process "$dest/Zhiye/Zhiye.exe" -WorkingDirectory "$env:TEMP" -ArgumentList "--smoke `"$test`"$mode" -PassThru
try {
    if (-not $p.WaitForExit(360000)) { throw 'Timed out' }
    if ($p.ExitCode -ne 0) { throw "Failed with $($p.ExitCode)" }
    $text = Get-Content "$test/smoke.log" -Raw
    if ($text -notlike '*PASS MCP*') { throw 'Missing UI completion' }
    if ($Models -and $text -notlike '*PASS Qwen + BGE*') { throw 'Model not verified' }
    if ($iteration -eq 2 -and $text -notlike '*PASS persisted approval*') { throw 'Relaunch not verified' }
    $server = [int]([regex]::Matches($text,'PID (\d+)')[-1].Groups[1].Value)
    if (!$server -or (Get-Process -Id $server -ErrorAction SilentlyContinue)) { throw 'Server did not exit' }
    'PASS no backend after close' | Add-Content "$test/smoke.log" -Encoding utf8
} finally {
    if (!$p.HasExited) { $p.Kill() }
    Get-Content "$test/*.log" -Encoding utf8 -ErrorAction SilentlyContinue
}

}
