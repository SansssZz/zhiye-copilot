$ErrorActionPreference = 'Stop'
Set-Location (Split-Path $PSScriptRoot)
$base = Join-Path $PWD 'portable'
$out = Join-Path $base 'Zhiye'
if (Test-Path $base) { throw "Choose a clean checkout without portable/." }
New-Item -ItemType Directory "$out/service" -Force | Out-Null
function CheckExit { if ($LASTEXITCODE -ne 0) { throw "Command failed: $LASTEXITCODE" } }
dotnet build windows/Zhiye.csproj -c Release -o "$out"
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
Copy-Item -Path *.py,requirements*.txt -Destination "$out/service"
Copy-Item -Path site,policies -Destination "$out/service" -Recurse
Copy-Item -Path windows/*.cmd,windows/README.txt -Destination "$out"
Copy-Item windows/Zhiye.csproj "$out/dependencies.xml"
python -m zipfile -c "$base/Zhiye-Windows-x64-v39.1.zip" "$out"
CheckExit
Get-FileHash "$base/Zhiye-Windows-x64-v39.1.zip" -Algorithm SHA256
