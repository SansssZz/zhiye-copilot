$ErrorActionPreference = 'Stop'
Set-Location (Split-Path (Split-Path $PSScriptRoot))
$base = Join-Path $PWD 'portable'
$out = Join-Path $base 'Zhiye'
$service = Join-Path $out 'service'
if (Test-Path $base) { throw "Choose a clean checkout without portable/." }
New-Item -ItemType Directory $service -Force | Out-Null
function CheckExit { if ($LASTEXITCODE -ne 0) { throw "Command failed: $LASTEXITCODE" } }
dotnet build desktop/windows/Zhiye.csproj -c Release -p:DebugType=None -p:DebugSymbols=false -o "$out"
CheckExit
nuget install python -Version 3.12.10 -Source https://api.nuget.org/v3/index.json -OutputDirectory "$base/sdk" -NonInteractive -ExcludeVersion
CheckExit
Move-Item "$base/sdk/python/tools" "$out/runtime"
Copy-Item "$base/sdk/python/*.txt" "$out" -ErrorAction SilentlyContinue
$python = "$out/runtime/python.exe"
python -m pip --python "$python" install --disable-pip-version-check --no-compile --only-binary=:all: -r requirements.txt pip
CheckExit
& $python -s -B -m pip check
CheckExit
& $python -s -B -m pip list --format=freeze | Out-File "$out/packages.txt" -Encoding utf8
CheckExit
# Assemble tracked runtime files only. No user state, git metadata or model files.
$files = @('launch.py','fetch_models.py','requirements.txt','requirements-local.txt','desktop/server.py','desktop/__init__.py',
    'frontend/index.html','frontend/style.css','frontend/dist/workspace.js','frontend/studio.html',
    'versions/chat-eval.json','versions/retrieval.json','versions/v2/dashboard.json',
    'benchmarks/sources.json','backend/business/skills.json')
$files += git -c core.quotePath=false ls-files 'backend/*.py'
CheckExit
foreach ($file in $files) {
    $target = Join-Path $service $file
    New-Item -ItemType Directory (Split-Path $target) -Force | Out-Null
    Copy-Item -LiteralPath $file -Destination $target
}
New-Item -ItemType Directory "$service/policies" -Force | Out-Null
Copy-Item policies/*.md "$service/policies"
if ((Get-ChildItem "$service/policies" -Filter *.md).Count -ne 30) {throw 'Unexpected policy count'}
Copy-Item -Path desktop/windows/*.cmd,desktop/windows/README.txt -Destination "$out"
Copy-Item desktop/windows/Zhiye.csproj "$out/dependencies.xml"
$webVersion = ([xml](Get-Content -Raw desktop/windows/Zhiye.csproj)).Project.ItemGroup.PackageReference.Version
$webFolder = Join-Path "$HOME/.nuget/packages/microsoft.web.webview2" "$webVersion"
Get-ChildItem -Path "$webFolder" -File -Filter "*LICENSE*" | ForEach-Object {Copy-Item $_.FullName "$out/WebView2-$($_.Name)"}
python scripts/check_portable.py "$base/Zhiye-Windows-x64-v40.0.zip" --build "$out"
CheckExit
Get-FileHash "$base/Zhiye-Windows-x64-v40.0.zip" -Algorithm SHA256
