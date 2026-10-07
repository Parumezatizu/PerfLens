$ErrorActionPreference='Stop'
$b='C:\PerfLens-E2E\investigation\presentmon-clean-isolation-20261007';$src=Join-Path $b 'standard'
$msbuild='C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\MSBuild\Current\Bin\MSBuild.exe'
$include='C:\PerfLens-E2E\investigation\presentmon-live-instrumentation-20261006\src-20261007\IntelPresentMon\CommonUtilities\vcpkg_installed\x64-windows-static\include'
$exe=Join-Path $src 'PresentMon\build\Release\PresentMon-2.5.1-x64.exe'
$before=(Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant()
$buildArguments=@('/m:1','/nr:false','/p:Platform=x64','/p:Configuration=Release',"/p:vcInstalledIncludeDirectory=$include",'/v:minimal','PresentMon\ConsoleApplication.sln')
Push-Location $src
try {& $msbuild @buildArguments 1> (Join-Path $b 'standard-recheck.stdout.txt') 2> (Join-Path $b 'standard-recheck.stderr.txt');$rc=$LASTEXITCODE}finally{Pop-Location}
$after=(Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant()
@{variant='standard';build_exit_code=$rc;sha256_before=$before;sha256_after=$after;binary_unchanged=($before -eq $after);source_sha256=(Get-FileHash -LiteralPath (Join-Path $src 'PresentData\PresentMonTraceSession.cpp') -Algorithm SHA256).Hash.ToLowerInvariant()} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $b 'standard-build-record.json') -Encoding UTF8
Get-Content -LiteralPath (Join-Path $b 'standard-build-record.json')
if($rc -ne 0){throw 'Standard build recheck failed'}
