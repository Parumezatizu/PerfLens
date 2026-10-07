$ErrorActionPreference='Stop'
$b='C:\PerfLens-E2E\investigation\presentmon-clean-isolation-20261007'
$zip=Join-Path $b 'upstream-source.zip'
$expected='c7a5672f88f77398d64ddf94a51c0e3378042ef61d87ddd0ee25b06289bc2d79'
if((Get-FileHash -LiteralPath $zip -Algorithm SHA256).Hash.ToLowerInvariant() -ne $expected){throw 'Archive hash mismatch'}
$msbuild='C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\MSBuild\Current\Bin\MSBuild.exe'
$include='C:\PerfLens-E2E\investigation\presentmon-live-instrumentation-20261006\src-20261007\IntelPresentMon\CommonUtilities\vcpkg_installed\x64-windows-static\include'
if(!(Test-Path -LiteralPath $include)){throw 'Existing dependency header path missing'}
$results=@()
foreach($variant in @('standard','independent')){
 $src=Join-Path $b $variant
 if(Test-Path -LiteralPath $src){throw 'Refusing existing source destination'}
 Expand-Archive -LiteralPath $zip -DestinationPath $src
 $file=Join-Path $src 'PresentData\PresentMonTraceSession.cpp'
 $text=[IO.File]::ReadAllText($file)
 $before=(Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant()
 if($text.Contains('PRESENTMON_DIAG')){throw 'Diagnostic input unexpectedly present'}
 if($variant -eq 'independent'){
  $old='sessionProps.LogFileMode = EVENT_TRACE_REAL_TIME_MODE;'
  if([regex]::Matches($text,[regex]::Escape($old)).Count -ne 1){throw 'Expected exactly one realtime mode assignment'}
  $text=$text.Replace($old,'sessionProps.LogFileMode = EVENT_TRACE_REAL_TIME_MODE | EVENT_TRACE_INDEPENDENT_SESSION_MODE;')
  $text=$text -replace "`r?`n","`r`n"
  [IO.File]::WriteAllText($file,$text,(New-Object System.Text.UTF8Encoding($false)))
 }
 $after=(Get-FileHash -LiteralPath $file -Algorithm SHA256).Hash.ToLowerInvariant()
 $log=Join-Path $b ($variant+'-build.stdout.txt');$err=Join-Path $b ($variant+'-build.stderr.txt')
 $args=@('/m:1','/nr:false','/p:Platform=x64','/p:Configuration=Release',"/p:vcInstalledIncludeDirectory=$include",'/p:MSBUILDDISABLENODEREUSE=1','/v:minimal','PresentMon\ConsoleApplication.sln')
 $p=Start-Process -FilePath $msbuild -ArgumentList $args -WorkingDirectory $src -Wait -PassThru -RedirectStandardOutput $log -RedirectStandardError $err
 $exe=Join-Path $src 'PresentMon\build\Release\PresentMon-2.5.1-x64.exe'
 $rec=[ordered]@{variant=$variant;build_exit_code=$p.ExitCode;source_sha256_before=$before;source_sha256_after=$after;executable=$exe;sha256=$null;archive_sha256=$expected;upstream_commit='3e06c7dcb922e411bae38503b51ab501be61c37f';diagnostic_instrumentation=$false;event_id_filter='upstream unchanged'}
 if(Test-Path -LiteralPath $exe){$rec.sha256=(Get-FileHash -LiteralPath $exe -Algorithm SHA256).Hash.ToLowerInvariant()}
 $results+=$rec
 $results | ConvertTo-Json -Depth 5 | Set-Content -LiteralPath (Join-Path $b 'build-records.json') -Encoding UTF8
 if($p.ExitCode -ne 0){Get-Content -LiteralPath $log | Select-Object -Last 25;throw 'Build failed'}
}
$results | ConvertTo-Json -Depth 5
