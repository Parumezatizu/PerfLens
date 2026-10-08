$ErrorActionPreference = 'Stop'
$base = $PSScriptRoot
$project = 'C:\PerfLens-E2E\project'
$python = Join-Path $env:LOCALAPPDATA 'Python\bin\python.exe'
$taskName = 'PerfLens-ApprovedPeerCounterfactual-20261008-r1'
$expectedSid = 'S-1-5-21-1226461137-614911186-2841640864-1001'
$taskScript = Join-Path $base 'run_peer_counterfactual_task.ps1'
$statusPath = Join-Path $base 'run_peer_counterfactual_task-status.json'
$stdoutPath = Join-Path $base 'run_peer_counterfactual_task.stdout.txt'
$stderrPath = Join-Path $base 'run_peer_counterfactual_task.stderr.txt'
$runner = Join-Path $base 'run_peer_counterfactual.py'
$expectedGateSha256 = '984B6D95AC4C06EC6698541614BE145AB1EC5BC6F96DE7362CF2786F9BAF98B3'
$expectedObserverSha256 = 'FB71D3CB73DB1122F95F712F5E5583192B7636DE8A771C5D76917B65C6AEB896'

foreach ($path in @($python, $runner, (Join-Path $base 'trace_gate.exe'), (Join-Path $base 'EtwLostEventObserver.exe'))) {
  if (!(Test-Path -LiteralPath $path -PathType Leaf)) { throw "Required file missing: $path" }
}
if ((Get-FileHash -LiteralPath (Join-Path $base 'trace_gate.exe') -Algorithm SHA256).Hash -ne $expectedGateSha256) { throw 'Trace gate SHA-256 differs from the reviewed build.' }
if ((Get-FileHash -LiteralPath (Join-Path $base 'EtwLostEventObserver.exe') -Algorithm SHA256).Hash -ne $expectedObserverSha256) { throw 'Event 19 observer SHA-256 differs from the reviewed build.' }
$currentSid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
if ($currentSid -ne $expectedSid) { throw "SSH account SID differs from the approved local account: $currentSid" }
function Test-Session3ExplorerOwner([string]$sid) {
  foreach ($process in Get-CimInstance Win32_Process -Filter "Name='explorer.exe'") {
    if ($process.SessionId -ne 3) { continue }
    $owner = Invoke-CimMethod -InputObject $process -MethodName GetOwnerSid
    if ($owner.ReturnValue -eq 0 -and $owner.Sid -eq $sid) { return $true }
  }
  return $false
}
if (!(Test-Path -LiteralPath (Join-Path $project 'tools\windows_e2e\swapchain_workload.py') -PathType Leaf)) { throw 'D3D11 workload is missing.' }
if (!(Test-Path -LiteralPath (Join-Path $project 'src\perflens\components\presentmon\PresentMon.exe') -PathType Leaf)) { throw 'Bundled PresentMon is missing.' }
if (!(Test-Path -LiteralPath (Join-Path $env:USERPROFILE 'Desktop') -PathType Container)) { throw 'Interactive desktop profile missing.' }
if (!(Test-Session3ExplorerOwner $expectedSid)) { throw 'Interactive Session 3 does not contain Explorer owned by the approved account.' }
if (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue) { throw "Refusing to overwrite scheduled task: $taskName" }
foreach ($path in @($taskScript, $statusPath, $stdoutPath, $stderrPath)) {
  if (Test-Path -LiteralPath $path) { throw "Refusing to overwrite prior run file: $path" }
}

$scriptBody = @'
$ErrorActionPreference = 'Stop'
$base = $PSScriptRoot
$project = 'C:\PerfLens-E2E\project'
$python = Join-Path $env:LOCALAPPDATA 'Python\bin\python.exe'
$runner = Join-Path $base 'run_peer_counterfactual.py'
$expectedSid = 'S-1-5-21-1226461137-614911186-2841640864-1001'
$expectedGateSha256 = '984B6D95AC4C06EC6698541614BE145AB1EC5BC6F96DE7362CF2786F9BAF98B3'
$expectedObserverSha256 = 'FB71D3CB73DB1122F95F712F5E5583192B7636DE8A771C5D76917B65C6AEB896'
$statusPath = Join-Path $base 'run_peer_counterfactual_task-status.json'
$stdoutPath = Join-Path $base 'run_peer_counterfactual_task.stdout.txt'
$stderrPath = Join-Path $base 'run_peer_counterfactual_task.stderr.txt'
$sid = [System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$identity = [System.Security.Principal.WindowsIdentity]::GetCurrent()
$principal = [System.Security.Principal.WindowsPrincipal]::new($identity)
$groupOutput = & (Join-Path $env:WINDIR 'System32\whoami.exe') /groups
if ($LASTEXITCODE -ne 0) { throw "whoami /groups failed: $LASTEXITCODE" }
$groupText = $groupOutput -join "`n"
$integritySid = @([regex]::Matches($groupText, 'S-1-16-\d+') | ForEach-Object { $_.Value } | Sort-Object -Unique)
$sessionId = [System.Diagnostics.Process]::GetCurrentProcess().SessionId
$state = 'failed'
$exitCode = 1
$errorText = $null
$resultPath = $null
$taskFinished = $false
try {
  $session3Explorer = $false
  foreach ($process in Get-CimInstance Win32_Process -Filter "Name='explorer.exe'") {
    if ($process.SessionId -ne 3) { continue }
    $owner = Invoke-CimMethod -InputObject $process -MethodName GetOwnerSid
    if ($owner.ReturnValue -eq 0 -and $owner.Sid -eq $expectedSid) { $session3Explorer = $true; break }
  }
  if (!$session3Explorer) { throw 'Interactive Session 3 does not contain Explorer owned by the approved account.' }
  if ($sessionId -ne 3) { throw "Scheduled task process is not in Session 3: $sessionId" }
  if ($sid -ne $expectedSid) { throw "Scheduled task user SID differs from the approved local account: $sid" }
  if (!$principal.IsInRole([System.Security.Principal.WindowsBuiltInRole]::Administrator)) { throw 'Scheduled task did not receive a high-integrity administrator token.' }
  if ($integritySid -notcontains 'S-1-16-12288') { throw "Scheduled task integrity is not High: $($integritySid -join ',')" }
  if ((Get-FileHash -LiteralPath (Join-Path $base 'trace_gate.exe') -Algorithm SHA256).Hash -ne $expectedGateSha256) { throw 'Trace gate SHA-256 differs from the reviewed build.' }
  if ((Get-FileHash -LiteralPath (Join-Path $base 'EtwLostEventObserver.exe') -Algorithm SHA256).Hash -ne $expectedObserverSha256) { throw 'Event 19 observer SHA-256 differs from the reviewed build.' }
  & (Join-Path $base 'trace_gate.exe') --self-test
  if ($LASTEXITCODE -ne 0) { throw "Trace gate self-test failed before the authorized experiment: $LASTEXITCODE" }
  $p = Start-Process -FilePath $python -ArgumentList @($runner) -WorkingDirectory $project -PassThru -Wait -RedirectStandardOutput $stdoutPath -RedirectStandardError $stderrPath
  $exitCode = $p.ExitCode
  $state = if ($exitCode -eq 0) { 'complete' } else { 'failed' }
  $resultPath = Get-ChildItem -LiteralPath (Join-Path $base 'results') -Filter 'experiment-report.json' -Recurse -ErrorAction SilentlyContinue | Sort-Object LastWriteTimeUtc -Descending | Select-Object -First 1 -ExpandProperty FullName
} catch {
  $errorText = $_.Exception.Message
} finally {
  @{
    state = $state
    exit_code = $exitCode
    error = $errorText
    result_path = $resultPath
    user_sid = $sid
    session_id = $sessionId
    integrity_sid = $integritySid
    completed_utc = [DateTime]::UtcNow.ToString('o')
  } | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $statusPath -Encoding UTF8
}
if ($exitCode -ne 0 -or $errorText) { exit 1 }
'@
Set-Content -LiteralPath $taskScript -Value $scriptBody -Encoding UTF8

$principal = New-ScheduledTaskPrincipal -UserId ([System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value) -LogonType Interactive -RunLevel Highest
$action = New-ScheduledTaskAction -Execute (Join-Path $env:WINDIR 'System32\WindowsPowerShell\v1.0\powershell.exe') -Argument "-NoProfile -ExecutionPolicy Bypass -File `"$taskScript`"" -WorkingDirectory $project
$settings = New-ScheduledTaskSettingsSet -ExecutionTimeLimit ([TimeSpan]::Zero) -MultipleInstances IgnoreNew
$registered = $false
try {
  Register-ScheduledTask -TaskName $taskName -Action $action -Principal $principal -Settings $settings | Out-Null
  $registered = $true
  Start-ScheduledTask -TaskName $taskName
  $startTime = Get-Date
  $deadline = $startTime.AddMinutes(46)
  while ((Get-Date) -lt $deadline) {
    $scheduled = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    if (!$scheduled) { $taskFinished = $true; break }
    $active = $scheduled.State -in @('Running', 'Queued')
    $hasStatus = Test-Path -LiteralPath $statusPath
    if ($hasStatus -and !$active) { $taskFinished = $true; break }
    if (!$hasStatus -and !$active -and (Get-Date) -gt $startTime.AddSeconds(30)) { $taskFinished = $true; break }
    Start-Sleep -Seconds 2
  }
  $scheduled = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
  if ($scheduled -and $scheduled.State -in @('Running', 'Queued')) {
    throw "Task exceeded the observation window and remains running and registered as $taskName; it was not terminated. Evidence is under $base."
  }
  if (!$taskFinished) { throw "Task state could not be confirmed; task remains registered as $taskName." }
  if (!(Test-Path -LiteralPath $statusPath)) {
    $info = Get-ScheduledTaskInfo -TaskName $taskName -ErrorAction SilentlyContinue
    throw "Task ended without writing status; LastTaskResult=$($info.LastTaskResult). Evidence remains under $base."
  }
  $status = Get-Content -LiteralPath $statusPath -Raw | ConvertFrom-Json
  Get-Content -LiteralPath $statusPath
  if ($status.state -ne 'complete' -or $status.exit_code -ne 0) {
    if (Test-Path -LiteralPath $stderrPath) { Get-Content -LiteralPath $stderrPath }
    throw 'Approved counterfactual did not complete successfully; partial evidence was preserved.'
  }
  if (Test-Path -LiteralPath $stdoutPath) { Get-Content -LiteralPath $stdoutPath }
} finally {
  if ($registered -and !$taskFinished) {
    $latestTask = Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue
    if (!$latestTask -or $latestTask.State -notin @('Running', 'Queued')) { $taskFinished = $true }
  }
  if ($registered -and $taskFinished -and (Get-ScheduledTask -TaskName $taskName -ErrorAction SilentlyContinue)) {
    Unregister-ScheduledTask -TaskName $taskName -Confirm:$false
  }
}
