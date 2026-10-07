$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
$set = Get-Counter -ListSet 'Event Tracing for Windows Session'
$counter = New-Object System.Diagnostics.PerformanceCounter('Event Tracing for Windows Session', 'Number of Real-Time Consumers', '20261005T150227Z_dwm.exe_b41992e7', $true)
try {
    [pscustomobject]@{
        TimestampUtc = (Get-Date).ToUniversalTime().ToString('o')
        CounterSetName = $set.CounterSetName
        CounterSetDescription = $set.Description
        CounterHelp = $counter.CounterHelp
        CounterType = [string]$counter.CounterType
        CounterPath = '\Event Tracing for Windows Session(20261005T150227Z_dwm.exe_b41992e7)\Number of Real-Time Consumers'
        Paths = $set.Paths
    } | ConvertTo-Json -Depth 4
} finally { $counter.Dispose() }
