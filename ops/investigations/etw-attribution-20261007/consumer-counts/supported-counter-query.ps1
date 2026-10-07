$ProgressPreference = 'SilentlyContinue'
$ErrorActionPreference = 'Stop'
$sessions = @('20261005T150227Z_dwm.exe_b41992e7', 'RSXTraceSession', 'discord_game_perf', 'PMService')
$paths = @($sessions | ForEach-Object { '\Event Tracing for Windows Session(' + $_ + ')\Number of Real-Time Consumers' })
Get-Counter -Counter $paths -MaxSamples 3 -SampleInterval 1 | ForEach-Object {
    $timestamp = $_.Timestamp.ToUniversalTime().ToString('o')
    $_.CounterSamples | Select-Object @{ n='TimestampUtc'; e={$timestamp} }, Path, InstanceName, CookedValue, RawValue, Status
} | ConvertTo-Json -Depth 4
