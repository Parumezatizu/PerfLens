$ErrorActionPreference='Stop'
$zip='C:\PerfLens-E2E\investigation\presentmon-package-stage-20261008.zip'
$dest='C:\PerfLens-E2E\investigation\presentmon-package-stage-20261008'
if(Test-Path -LiteralPath $dest){throw 'Refusing existing stage destination'}
Expand-Archive -LiteralPath $zip -DestinationPath $dest
$python=Join-Path $env:LOCALAPPDATA 'Python\bin\python.exe'
if(!(Test-Path -LiteralPath $python)){throw 'Existing Python runtime not found'}
& $python (Join-Path $dest 'scripts\verify_stage.py') --self-test
$rc=$LASTEXITCODE
if($rc -ne 0){throw "Stage verification failed: $rc"}
@{utc=[DateTime]::UtcNow.ToString('o');exit_code=$rc;stage=$dest;candidate_sha256=(Get-FileHash -LiteralPath (Join-Path $dest 'candidate\PresentMon.exe') -Algorithm SHA256).Hash.ToLowerInvariant()} | ConvertTo-Json
