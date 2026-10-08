$ErrorActionPreference = 'Stop'
$base = $PSScriptRoot
$vcvars = 'C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat'
if (!(Test-Path -LiteralPath $vcvars)) { throw "MSVC environment not found: $vcvars" }

function Invoke-MsvcBuild([string]$arguments) {
  $command = '"' + $vcvars + '" && cl.exe /nologo /std:c++17 /EHsc /W4 /DUNICODE /D_UNICODE ' + $arguments
  & cmd.exe /d /s /c $command
  if ($LASTEXITCODE -ne 0) { throw "MSVC returned $LASTEXITCODE for: $arguments" }
}

Invoke-MsvcBuild ('"' + (Join-Path $base 'trace_gate.cpp') + '" /Fe:"' + (Join-Path $base 'trace_gate.exe') + '" /Fo:"' + (Join-Path $base 'trace_gate.obj') + '" /link advapi32.lib pdh.lib ole32.lib')
Invoke-MsvcBuild ('"' + (Join-Path $base 'etw_lost_event_observer.cpp') + '" /Fe:"' + (Join-Path $base 'EtwLostEventObserver.exe') + '" /Fo:"' + (Join-Path $base 'EtwLostEventObserver.obj') + '" /link advapi32.lib')

$wrapperPath = Join-Path $base 'execute_peer_counterfactual.ps1'
$tokens = $null
$errors = $null
[System.Management.Automation.Language.Parser]::ParseFile($wrapperPath, [ref]$tokens, [ref]$errors) | Out-Null
if ($errors.Count) { throw "PowerShell parse failed for $wrapperPath : $($errors -join '; ')" }
$wrapperText = Get-Content -LiteralPath $wrapperPath -Raw
$taskBodyMatch = [regex]::Match($wrapperText, "(?s)\`$scriptBody\s*=\s*@'\r?\n(.*?)\r?\n'@")
if (!$taskBodyMatch.Success) { throw 'Could not locate the scheduled task script body for parsing.' }
$taskTokens = $null
$taskErrors = $null
[System.Management.Automation.Language.Parser]::ParseInput($taskBodyMatch.Groups[1].Value, [ref]$taskTokens, [ref]$taskErrors) | Out-Null
if ($taskErrors.Count) { throw "Scheduled task script parse failed: $($taskErrors -join '; ')" }

@{
  gate_sha256 = (Get-FileHash -LiteralPath (Join-Path $base 'trace_gate.exe') -Algorithm SHA256).Hash
  observer_sha256 = (Get-FileHash -LiteralPath (Join-Path $base 'EtwLostEventObserver.exe') -Algorithm SHA256).Hash
  powershell_parse = 'pass'
  built_utc = [DateTime]::UtcNow.ToString('o')
} | ConvertTo-Json | Set-Content -LiteralPath (Join-Path $base 'build-result.json') -Encoding UTF8
