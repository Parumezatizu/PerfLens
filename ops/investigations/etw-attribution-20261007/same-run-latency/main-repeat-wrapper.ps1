$ErrorActionPreference = 'Stop'
$base = 'C:\PerfLens-E2E\investigation\same-run-latency-20261008'
$taskName = 'PerfLens-SameRun-Latency-Main-20261008'
$taskScript = Join-Path $base 'main-repeat-task.ps1'
$statusPath = Join-Path $base 'main-repeat-task-status.json'
$python = Join-Path $env:LOCALAPPDATA 'Python\bin\python.exe'
$runner = Join-Path $base 'run_harness.py'
if (!(Test-Path -LiteralPath $python)) { throw "Python runtime not found: $python" }
if (!(Test-Path -LiteralPath $runner)) { throw "Runner not found: $runner" }
if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) { throw "Refusing to overwrite existing task: $taskName" }
if (!(Test-Path -LiteralPath (Join-Path $env:USERPROFILE 'Desktop'))) { throw 'Interactive desktop profile missing.' }
$sessionIds = @(Get-Process explorer -ErrorAction SilentlyContinue | Select-Object -ExpandProperty SessionId -Unique)
if ($sessionIds -notcontains 3) { throw "Interactive Session 3 unavailable: $($sessionIds -join ',')" }
@'
$ErrorActionPreference = 'Stop'
$base = 'C:\PerfLens-E2E\investigation\same-run-latency-20261008'
$python = Join-Path $env:LOCALAPPDATA 'Python\bin\python.exe'
$runner = Join-Path $base 'run_harness.py'
$stdout = Join-Path $base 'main-repeat-runner.stdout.txt'
$stderr = Join-Path $base 'main-repeat-runner.stderr.txt'
$statusPath = Join-Path $base 'main-repeat-task-status.json'
$p = Start-Process -FilePath $python -ArgumentList @($runner,'--root','C:\PerfLens-E2E\investigation\presentmon-clean-isolation-20261007\product-clone','--base',$base,'--recording','on') -WorkingDirectory 'C:\PerfLens-E2E\project' -PassThru -Wait -RedirectStandardOutput $stdout -RedirectStandardError $stderr
$state = if ($p.ExitCode -eq 0) { 'complete' } else { 'failed' }
@{ state = $state; exit_code = $p.ExitCode; completed_utc = [DateTime]::UtcNow.ToString('o'); pid = $p.Id } | ConvertTo-Json | Set-Content -LiteralPath $statusPath -Encoding UTF8
'@ | Set-Content -LiteralPath $taskScript -Encoding UTF8
$principal = New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value) -LogonType Interactive -RunLevel Highest
$action = New-ScheduledTaskAction -Execute (Join-Path $env:WINDIR 'System32\WindowsPowerShell\v1.0\powershell.exe') -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$taskScript`"" -WorkingDirectory 'C:\PerfLens-E2E\project'
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit (New-TimeSpan -Minutes 4) -MultipleInstances IgnoreNew
try {
  Remove-Item -LiteralPath $statusPath -Force -ErrorAction SilentlyContinue
  Register-ScheduledTask -TaskName $taskName -Action $action -Principal $principal -Settings $settings | Out-Null
  Start-ScheduledTask -TaskName $taskName
  $deadline = (Get-Date).AddMinutes(3)
  while (!(Test-Path -LiteralPath $statusPath) -and (Get-Date) -lt $deadline) { Start-Sleep -Seconds 1 }
  if (!(Test-Path -LiteralPath $statusPath)) { throw 'Timed out waiting for same-run latency main repeat.' }
  $status = Get-Content -LiteralPath $statusPath -Raw | ConvertFrom-Json
  Get-Content -LiteralPath $statusPath
  if ($status.state -ne 'complete' -or $status.exit_code -ne 0) {
    Get-Content -LiteralPath (Join-Path $base 'main-repeat-runner.stderr.txt') -ErrorAction SilentlyContinue
    throw 'Same-run latency main repeat did not complete successfully.'
  }
  Get-Content -LiteralPath (Join-Path $base 'main-repeat-runner.stdout.txt')
} finally {
  if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) { Unregister-ScheduledTask -TaskName $taskName -Confirm:$false }
}
