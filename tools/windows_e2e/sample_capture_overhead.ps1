param(
    [Parameter(Mandatory = $true)]
    [ValidateSet('measurement_off', 'presentmon_only', 'presentmon_wpr')]
    [string]$Condition,

    [Parameter(Mandatory = $true)]
    [ValidatePattern('^[A-Za-z0-9._-]{1,80}$')]
    [string]$PairId,

    [ValidatePattern('^(?:|[A-Za-z0-9][A-Za-z0-9._:-]{0,127})$')]
    [string]$RunId = '',

    [Parameter(Mandatory = $true)]
    [ValidateRange(1, 20)]
    [int]$Replicate,

    [Parameter(Mandatory = $true)]
    [ValidateRange(1, 3)]
    [int]$RunOrder,

    [Parameter(Mandatory = $true)]
    [ValidateRange(30, 3600)]
    [int]$DurationSeconds,

    [Parameter(Mandatory = $true)]
    [ValidateScript({ $_ -ge 1000 -and $_ -le 10000 })]
    [int]$SampleIntervalMilliseconds,

    [Parameter(Mandatory = $true)]
    [string]$OutputFile,

    [ValidateCount(0, 16)]
    [int[]]$ProcessId = @()
)

$ErrorActionPreference = 'Stop'

if ($Condition -in @('presentmon_only', 'presentmon_wpr') -and [string]::IsNullOrWhiteSpace($RunId)) {
    throw 'RunId is required when PresentMon is enabled so saved CSV evidence can be matched to its Run.'
}

# Fail before the human starts a timed sample window if the output destination
# cannot be written. The final CreateNew below remains the race-safe guard.
$fullOutput = [System.IO.Path]::GetFullPath($OutputFile)
$outputDirectory = [System.IO.Path]::GetDirectoryName($fullOutput)
if (-not [System.IO.Directory]::Exists($outputDirectory)) {
    throw 'The output directory must exist before sampling starts.'
}
if ([System.IO.File]::Exists($fullOutput) -or [System.IO.Directory]::Exists($fullOutput)) {
    throw 'The output path already exists.'
}
$preflightPath = Join-Path $outputDirectory ('.perflens-writecheck-' + [guid]::NewGuid().ToString('N') + '.tmp')
$preflightStream = $null
$preflightCreated = $false
try {
    $preflightStream = [System.IO.File]::Open(
        $preflightPath,
        [System.IO.FileMode]::CreateNew,
        [System.IO.FileAccess]::Write,
        [System.IO.FileShare]::None
    )
    $preflightCreated = $true
}
finally {
    if ($preflightStream) { $preflightStream.Dispose() }
    if ($preflightCreated -and [System.IO.File]::Exists($preflightPath)) {
        [System.IO.File]::Delete($preflightPath)
    }
}

# Uses English PDH counter names but never creates, starts, stops, or queries an
# ETW/WPR session. Samples stay in memory and are written only after the window.
if (-not ('PdhEnglishCounterQuery' -as [type])) {
    Add-Type -TypeDefinition @'
using System;
using System.Collections.Generic;
using System.Diagnostics;
using System.Runtime.InteropServices;

public sealed class PdhEnglishCounterQuery : IDisposable
{
    [StructLayout(LayoutKind.Explicit)]
    private struct CounterValueUnion
    {
        [FieldOffset(0)] public long LargeValue;
        [FieldOffset(0)] public double DoubleValue;
        [FieldOffset(0)] public IntPtr StringValue;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct FormattedCounterValue
    {
        public uint CStatus;
        public CounterValueUnion Value;
    }

    [DllImport("pdh.dll", CharSet = CharSet.Unicode, EntryPoint = "PdhOpenQueryW")]
    private static extern uint PdhOpenQuery(string source, UIntPtr userData, out IntPtr query);

    [DllImport("pdh.dll", CharSet = CharSet.Unicode, EntryPoint = "PdhAddEnglishCounterW")]
    private static extern uint PdhAddEnglishCounter(IntPtr query, string path, UIntPtr userData, out IntPtr counter);

    [DllImport("pdh.dll", EntryPoint = "PdhCollectQueryData")]
    private static extern uint PdhCollectQueryData(IntPtr query);

    [DllImport("pdh.dll", CharSet = CharSet.Unicode, EntryPoint = "PdhGetFormattedCounterValue")]
    private static extern uint PdhGetFormattedCounterValue(
        IntPtr counter, uint format, out uint counterType, out FormattedCounterValue value);

    [DllImport("pdh.dll", EntryPoint = "PdhCloseQuery")]
    private static extern uint PdhCloseQuery(IntPtr query);

    [DllImport("kernel32.dll", EntryPoint = "GetSystemTimePreciseAsFileTime")]
    private static extern void GetSystemTimePreciseAsFileTime(out long fileTime);

    private const uint PdhFmtDouble = 0x00000200;
    private IntPtr _query;
    private long _lastCollectTimestamp;
    private readonly Dictionary<string, IntPtr> _counters = new Dictionary<string, IntPtr>();

    public long LastCollectTimestamp { get { return _lastCollectTimestamp; } }

    public static long GetPreciseUtcFileTimeTicks()
    {
        long value;
        GetSystemTimePreciseAsFileTime(out value);
        return value;
    }

    public PdhEnglishCounterQuery(string[] keys, string[] paths)
    {
        if (keys == null || paths == null || keys.Length == 0 || keys.Length != paths.Length)
            throw new ArgumentException("Counter key/path arrays must be non-empty and aligned.");

        uint status = PdhOpenQuery(null, UIntPtr.Zero, out _query);
        Check(status, "PdhOpenQuery");
        try
        {
            for (int i = 0; i < keys.Length; i++)
            {
                IntPtr counter;
                status = PdhAddEnglishCounter(_query, paths[i], UIntPtr.Zero, out counter);
                Check(status, "PdhAddEnglishCounter");
                _counters.Add(keys[i], counter);
            }
        }
        catch
        {
            Dispose();
            throw;
        }
    }

    public Dictionary<string, double> Collect()
    {
        _lastCollectTimestamp = Stopwatch.GetTimestamp();
        Check(PdhCollectQueryData(_query), "PdhCollectQueryData");
        var values = new Dictionary<string, double>(_counters.Count);
        foreach (KeyValuePair<string, IntPtr> item in _counters)
        {
            uint type;
            FormattedCounterValue value;
            Check(PdhGetFormattedCounterValue(item.Value, PdhFmtDouble, out type, out value),
                "PdhGetFormattedCounterValue");
            if (value.CStatus > 1 || Double.IsNaN(value.Value.DoubleValue) ||
                Double.IsInfinity(value.Value.DoubleValue))
                throw new InvalidOperationException("PDH returned an unavailable or non-finite counter value.");
            values.Add(item.Key, value.Value.DoubleValue);
        }
        return values;
    }

    public void Prime()
    {
        // Rate counters need two collected samples before formatting.
        _lastCollectTimestamp = Stopwatch.GetTimestamp();
        Check(PdhCollectQueryData(_query), "PdhCollectQueryData");
    }

    public void Dispose()
    {
        if (_query != IntPtr.Zero)
        {
            PdhCloseQuery(_query);
            _query = IntPtr.Zero;
        }
    }

    private static void Check(uint status, string operation)
    {
        if (status != 0)
            throw new InvalidOperationException(operation + " failed with PDH status 0x" + status.ToString("X8"));
    }
}
'@
}

function Add-CounterSpec {
    param([string]$Key, [string]$Path)
    $script:counterKeys.Add($Key)
    $script:counterPaths.Add($Path)
}

function Get-ProcessSnapshot {
    $processes = [System.Collections.Generic.List[object]]::new()
    foreach ($pidValue in $script:wantedPids) {
        try {
            $process = Get-Process -Id $pidValue -ErrorAction Stop
            $startFileTime = $process.StartTime.ToUniversalTime().ToFileTimeUtc()
            $cpu100ns = $process.UserProcessorTime.Ticks + $process.PrivilegedProcessorTime.Ticks
            $processes.Add([ordered]@{
                pid = [int]$process.Id
                creation_filetime_utc = [long]$startFileTime
                name = [string]$process.ProcessName
                cpu_100ns = [long]$cpu100ns
                working_set_bytes = [long]$process.WorkingSet64
                private_bytes = [long]$process.PrivateMemorySize64
                sample_status = 'available'
            })
        }
        catch {
            $processes.Add([ordered]@{
                pid = [int]$pidValue
                creation_filetime_utc = $null
                name = $null
                cpu_100ns = $null
                working_set_bytes = $null
                private_bytes = $null
                sample_status = 'unavailable'
            })
        }
    }
    return $processes.ToArray()
}

$computer = Get-CimInstance -ClassName Win32_ComputerSystem
$logicalCount = [int]$computer.NumberOfLogicalProcessors
$physicalCount = 0
foreach ($processor in (Get-CimInstance -ClassName Win32_Processor)) {
    $physicalCount += [int]$processor.NumberOfCores
}
if ($logicalCount -lt 1 -or $physicalCount -lt 1) {
    throw 'Windows did not report a usable CPU topology.'
}
if ($logicalCount -gt 64) {
    throw 'This sampler currently maps at most one 64-logical-processor Windows processor group.'
}
if (@($ProcessId | Where-Object { $_ -le 0 }).Count -gt 0) {
    throw 'Every supplied process ID must be a positive integer.'
}

$counterKeys = [System.Collections.Generic.List[string]]::new()
$counterPaths = [System.Collections.Generic.List[string]]::new()
$processorCounters = @(
    @{ name = 'processor_time_percent'; counter = '% Processor Time' },
    @{ name = 'privileged_time_percent'; counter = '% Privileged Time' },
    @{ name = 'dpc_time_percent'; counter = '% DPC Time' },
    @{ name = 'interrupt_time_percent'; counter = '% Interrupt Time' },
    @{ name = 'user_time_percent'; counter = '% User Time' }
)
for ($index = 0; $index -lt $logicalCount; $index++) {
    $group = [math]::Floor($index / 64)
    $number = $index % 64
    $instance = "$group,$number"
    foreach ($entry in $processorCounters) {
        Add-CounterSpec "processor.$instance.$($entry.name)" "\Processor Information($instance)\$($entry.counter)"
    }
}

$memoryCounters = @(
    @{ key = 'available_bytes'; path = '\Memory\Available Bytes' },
    @{ key = 'committed_bytes'; path = '\Memory\Committed Bytes' },
    @{ key = 'commit_limit_bytes'; path = '\Memory\Commit Limit' },
    @{ key = 'pool_nonpaged_bytes'; path = '\Memory\Pool Nonpaged Bytes' },
    @{ key = 'pool_paged_bytes'; path = '\Memory\Pool Paged Bytes' },
    @{ key = 'processor_queue_length'; path = '\System\Processor Queue Length' },
    @{ key = 'context_switches_per_second'; path = '\System\Context Switches/sec' }
)
foreach ($entry in $memoryCounters) {
    Add-CounterSpec "system.$($entry.key)" $entry.path
}

$query = [PdhEnglishCounterQuery]::new($counterKeys.ToArray(), $counterPaths.ToArray())
$samples = [System.Collections.Generic.List[object]]::new()
$clockAnchors = [System.Collections.Generic.List[object]]::new()
$wantedPids = @($ProcessId | Where-Object { $_ -gt 0 } | Select-Object -Unique)
$wantedPids += $PID
$wantedPids = @($wantedPids | Select-Object -Unique)
$sampleIntervalSeconds = $SampleIntervalMilliseconds / 1000.0
$counterFrequency = [double][System.Diagnostics.Stopwatch]::Frequency
$runIdValue = if ([string]::IsNullOrWhiteSpace($RunId)) { $null } else { $RunId }
$captureIdValue = [guid]::NewGuid().ToString('N')
$processBaseline = $null
$processBaselineElapsed = $null
$processBaselineTimeUtc = $null
$baselineCounterTimestamp = $null
$lastCounterTimestamp = $null
$windowStartUtc = $null
$windowStopUtc = $null
function Add-QpcUtcAnchor {
    param([string]$Label)
    $before = [System.Diagnostics.Stopwatch]::GetTimestamp()
    $utcFileTimeTicks = [PdhEnglishCounterQuery]::GetPreciseUtcFileTimeTicks()
    $after = [System.Diagnostics.Stopwatch]::GetTimestamp()
    $midpoint = [long][math]::Floor(($before + $after) / 2.0)
    $referenceNs = [long](($utcFileTimeTicks - 116444736000000000) * 100)
    $uncertaintyNs = [long][math]::Ceiling((($after - $before) / $counterFrequency) * 500000000.0) + 100
    $clockAnchors.Add([ordered]@{
        source_ticks = $midpoint
        reference_ns = $referenceNs
        uncertainty_ns = $uncertaintyNs
        label = $Label
    })
}
function New-CaptureDocument {
    param([ValidateSet('complete', 'interrupted')][string]$CaptureStatus)

    $sampleRows = $samples.ToArray()
    $observedStartUtc = $null
    $observedStopUtc = $null
    if ($sampleRows.Count -gt 0) {
        $observedStartUtc = [DateTimeOffset]::Parse($sampleRows[0].time_utc).ToUniversalTime().ToString('O')
        $observedStopUtc = [DateTimeOffset]::Parse($sampleRows[$sampleRows.Count - 1].time_utc).ToUniversalTime().ToString('O')
    }
    return [ordered]@{
        schema_version = 2
        kind = 'perflens.capture_overhead_samples'
        condition = $Condition
        pair_id = $PairId
        capture_id = $captureIdValue
        run_id = $runIdValue
        replicate = $Replicate
        run_order = $RunOrder
        capture_status = $CaptureStatus
        sample_count = $sampleRows.Count
        requested_duration_seconds = $DurationSeconds
        sample_interval_milliseconds = $SampleIntervalMilliseconds
        target_sample_interval_seconds = [math]::Round($targetSampleIntervalSeconds, 6)
        sampler_pid = $PID
        requested_process_ids = @($wantedPids | ForEach-Object { [int]$_ })
        measurement_window_start_utc = $windowStartUtc
        measurement_window_stop_utc = $windowStopUtc
        clock = [ordered]@{
            source = 'windows_qpc'
            qpc_frequency = [long]$counterFrequency
            measurement_window_start_ticks = $baselineCounterTimestamp
            measurement_window_stop_ticks = $lastCounterTimestamp
            anchors = $clockAnchors.ToArray()
        }
        observed_start_utc = $observedStartUtc
        observed_stop_utc = $observedStopUtc
        process_baseline = [ordered]@{
            elapsed_seconds = $processBaselineElapsed
            time_utc = $processBaselineTimeUtc
            processes = $processBaseline
        }
        topology = [ordered]@{
            physical_core_count = $physicalCount
            logical_processor_count = $logicalCount
        }
        event_loss = [ordered]@{
            status = 'not_collected_by_sampler'
            scope = 'ETW sessions are not queried or changed by this tool'
            sources = @()
        }
        samples = $sampleRows
        limitations = @(
            'One-second-or-slower samples do not capture sub-second CPU peaks.',
            'Process observations are limited to the supplied PIDs and this sampler process.',
            'Short-lived controller processes can exit between samples; measure their CPU separately if needed.',
            'At most 64 logical processors in one Windows processor group are mapped; larger topologies are rejected.'
        ) + $(if ($CaptureStatus -eq 'interrupted') { @('The requested sample window did not complete.') } else { @() })
    }
}
function Write-CaptureDocument {
    param([Parameter(Mandatory = $true)][System.Collections.IDictionary]$Document)

    $json = ConvertTo-Json -InputObject $Document -Depth 8
    $temporaryPath = Join-Path $outputDirectory ('.capture-overhead-' + [guid]::NewGuid().ToString('N') + '.tmp')
    $stream = $null
    try {
        $stream = [System.IO.File]::Open(
            $temporaryPath,
            [System.IO.FileMode]::CreateNew,
            [System.IO.FileAccess]::Write,
            [System.IO.FileShare]::None
        )
        $writer = [System.IO.StreamWriter]::new($stream, [System.Text.UTF8Encoding]::new($false))
        try {
            $writer.WriteLine($json)
            $writer.Flush()
        }
        finally {
            $writer.Dispose()
            $stream = $null
        }
        [System.IO.File]::Move($temporaryPath, $fullOutput)
    }
    finally {
        if ($stream) { $stream.Dispose() }
        if ([System.IO.File]::Exists($temporaryPath)) { [System.IO.File]::Delete($temporaryPath) }
    }
}
$sampleCount = [int][math]::Floor($DurationSeconds / $sampleIntervalSeconds)
$remainingSampleWindowSeconds = $DurationSeconds - ($sampleCount * $sampleIntervalSeconds)
if ($remainingSampleWindowSeconds -ge 1.0) {
    $sampleCount++
}
$targetSampleIntervalSeconds = if ($remainingSampleWindowSeconds -lt 1.0) {
    # Spread a sub-second tail across the requested window so the last interval
    # is still observed and the plan does not create a sub-second PDH rate sample.
    $DurationSeconds / $sampleCount
}
else {
    $sampleIntervalSeconds
}
if ($sampleCount -lt 3) {
    $query.Dispose()
    throw 'The requested duration must contain at least three samples.'
}

try {
    Write-Host "Ready: $Condition / $PairId / $DurationSeconds seconds. Prepare the fixed scene and ensure the approved capture mode is ready. Press Enter at the scene boundary to begin sampling."
    [void](Read-Host)

    # Establish a fresh rate-counter baseline at the boundary without formatting
    # counters; the first recorded sample is at least one interval later.
    Add-QpcUtcAnchor 'pdh_boundary_start'
    $windowStartUtc = [DateTimeOffset]::UtcNow.ToString('O')
    $query.Prime()
    $baselineCounterTimestamp = $query.LastCollectTimestamp
    $lastCounterTimestamp = $baselineCounterTimestamp
    $minimumCounterIntervalSeconds = 0.9
    $processBaseline = @(Get-ProcessSnapshot)
    $processBaselineElapsed = ([System.Diagnostics.Stopwatch]::GetTimestamp() - $baselineCounterTimestamp) / $counterFrequency
    $processBaselineTimeUtc = [DateTimeOffset]::UtcNow.ToString('O')
    for ($sampleIndex = 1; $sampleIndex -le $sampleCount; $sampleIndex++) {
        $targetElapsed = [math]::Min($sampleIndex * $targetSampleIntervalSeconds, $DurationSeconds)
        $minimumNextElapsed = (($lastCounterTimestamp + ($minimumCounterIntervalSeconds * $counterFrequency) - $baselineCounterTimestamp) / $counterFrequency)
        $targetElapsed = [math]::Max($targetElapsed, $minimumNextElapsed)
        $elapsedBeforeWait = ([System.Diagnostics.Stopwatch]::GetTimestamp() - $baselineCounterTimestamp) / $counterFrequency
        $remainingMilliseconds = ($targetElapsed - $elapsedBeforeWait) * 1000.0
        if ($remainingMilliseconds -gt 0) {
            Start-Sleep -Milliseconds ([int][math]::Ceiling($remainingMilliseconds))
        }
        $counterSnapshot = $query.Collect()
        $counterTimestamp = $query.LastCollectTimestamp
        Add-QpcUtcAnchor "pdh_sample_$sampleIndex"
        $elapsed = ($counterTimestamp - $baselineCounterTimestamp) / $counterFrequency
        $counterIntervalSeconds = ($counterTimestamp - $lastCounterTimestamp) / $counterFrequency
        $lastCounterTimestamp = $counterTimestamp
        $now = [DateTimeOffset]::UtcNow.ToString('O')
        $processors = [System.Collections.Generic.List[object]]::new()
        for ($index = 0; $index -lt $logicalCount; $index++) {
            $group = [math]::Floor($index / 64)
            $number = $index % 64
            $instance = "$group,$number"
            $processors.Add([ordered]@{
                instance = $instance
                processor_time_percent = $counterSnapshot["processor.$instance.processor_time_percent"]
                privileged_time_percent = $counterSnapshot["processor.$instance.privileged_time_percent"]
                dpc_time_percent = $counterSnapshot["processor.$instance.dpc_time_percent"]
                interrupt_time_percent = $counterSnapshot["processor.$instance.interrupt_time_percent"]
                user_time_percent = $counterSnapshot["processor.$instance.user_time_percent"]
            })
        }
        $memory = [ordered]@{}
        $systemCounters = [ordered]@{}
        foreach ($entry in $memoryCounters) {
            if ($entry.key -in @('processor_queue_length', 'context_switches_per_second')) {
                $systemCounters[$entry.key] = $counterSnapshot["system.$($entry.key)"]
            }
            else {
                $memory[$entry.key] = $counterSnapshot["system.$($entry.key)"]
            }
        }
        $processes = @(Get-ProcessSnapshot)
        $processSnapshotElapsed = ([System.Diagnostics.Stopwatch]::GetTimestamp() - $baselineCounterTimestamp) / $counterFrequency
        $processSnapshotUtc = [DateTimeOffset]::UtcNow.ToString('O')
        $samples.Add([ordered]@{
            elapsed_seconds = [math]::Round($elapsed, 6)
            qpc_ticks = [long]$counterTimestamp
            counter_interval_seconds = [math]::Round($counterIntervalSeconds, 6)
            process_snapshot_elapsed_seconds = [math]::Round($processSnapshotElapsed, 6)
            process_snapshot_time_utc = $processSnapshotUtc
            time_utc = $now
            processors = $processors.ToArray()
            memory = $memory
            system_counters = $systemCounters
            processes = $processes
        })
    }
    $windowStopUtc = [DateTimeOffset]::UtcNow.ToString('O')
    Add-QpcUtcAnchor 'pdh_boundary_stop'
    $document = New-CaptureDocument -CaptureStatus 'complete'
    Write-CaptureDocument -Document $document
    Write-Host 'capture overhead sample JSON written'
}
catch {
    $captureError = $_
    if ($samples.Count -ge 2 -and $null -ne $baselineCounterTimestamp -and $null -ne $processBaseline) {
        try {
            $windowStopUtc = [DateTimeOffset]::UtcNow.ToString('O')
            Add-QpcUtcAnchor 'pdh_interrupted'
            $partialDocument = New-CaptureDocument -CaptureStatus 'interrupted'
            Write-CaptureDocument -Document $partialDocument
            Write-Warning 'An interrupted capture record was saved; it must not be used as a complete condition.'
        }
        catch {
            Write-Warning 'The interrupted capture record could not be saved.'
        }
    }
    throw $captureError
}
finally {
    $query.Dispose()
}
