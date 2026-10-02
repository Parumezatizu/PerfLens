[CmdletBinding()]
param(
    [string]$TracePath = 'C:\Users\Parumezatizu\Documents\WPR Files\DESKTOP-97DRT2H.10-02-2026.21-37-23.etl',
    [string]$ExtractorPath,
    [string]$OutputRoot = (Join-Path $env:LOCALAPPDATA 'PerfLens\wpr_etl'),
    [double]$MaxPrivateMemoryGB = 22.0,
    [double]$MinAvailableRamGB = 2.0,
    [double]$MinAvailableCommitGB = 4.0,
    [double]$StartAvailableRamGB = 6.0,
    [double]$StartAvailableCommitGB = 24.0,
    [switch]$InventoryOnly
)

$ErrorActionPreference = 'Stop'
Set-StrictMode -Version Latest

if ([string]::IsNullOrWhiteSpace($ExtractorPath)) {
    $ExtractorPath = Join-Path $PSScriptRoot 'publish\win-x64\WprEtlExtractor.exe'
}

function Get-BinaryInfo([string]$Path) {
    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) { return $null }
    $file = Get-Item -LiteralPath $Path
    [pscustomobject]@{
        path = $file.FullName
        file_version = $file.VersionInfo.FileVersion
        product_version = $file.VersionInfo.ProductVersion
        length_bytes = $file.Length
    }
}

function Get-Inventory {
    $storePackages = @(Get-AppxPackage -Name 'Microsoft.WindowsPerformanceAnalyzer' -ErrorAction SilentlyContinue |
        ForEach-Object {
            $install = $_.InstallLocation
            [pscustomobject]@{
                package_full_name = $_.PackageFullName
                package_version = $_.Version.ToString()
                install_location = $install
                wpa = Get-BinaryInfo (Join-Path $install 'wpa.exe')
                wpaexporter = Get-BinaryInfo (Join-Path $install 'wpaexporter.exe')
            }
        })

    $toolkitRoots = @(
        (Join-Path ${env:ProgramFiles(x86)} 'Windows Kits\10\Windows Performance Toolkit'),
        (Join-Path $env:ProgramFiles 'Windows Kits\10\Windows Performance Toolkit')
    ) | Select-Object -Unique
    $legacyBinaries = @(
        foreach ($root in $toolkitRoots) {
            foreach ($name in @('wpa.exe', 'wpaexporter.exe', 'wpr.exe', 'xperf.exe')) {
                $binary = Get-BinaryInfo (Join-Path $root $name)
                if ($null -ne $binary) { $binary }
            }
        }
    )

    $os = Get-CimInstance Win32_OperatingSystem
    $computer = Get-CimInstance Win32_ComputerSystem
    $memory = Get-CimInstance Win32_OperatingSystem
    $processors = @(Get-CimInstance Win32_Processor)
    $pageFiles = @(Get-CimInstance Win32_PageFileUsage -ErrorAction SilentlyContinue)
    $dotnetRuntimes = @()
    $dotnet = Get-Command dotnet.exe -ErrorAction SilentlyContinue
    if ($null -ne $dotnet) {
        $dotnetRuntimes = @(& $dotnet.Source --list-runtimes 2>$null)
    }

    [pscustomobject]@{
        captured_utc = [DateTimeOffset]::UtcNow.ToString('O')
        computer_name = $env:COMPUTERNAME
        os_caption = $os.Caption
        os_version = $os.Version
        os_build = $os.BuildNumber
        logical_processor_count = $computer.NumberOfLogicalProcessors
        physical_core_count = [int](($processors | Measure-Object -Property NumberOfCores -Sum).Sum)
        cpu_models = @($processors | ForEach-Object { $_.Name.Trim() } | Select-Object -Unique)
        total_memory_bytes = [int64]$computer.TotalPhysicalMemory
        available_memory_bytes = [int64]$memory.FreePhysicalMemory * 1KB
        available_commit_bytes = [int64]$memory.FreeVirtualMemory * 1KB
        pagefiles = @($pageFiles | ForEach-Object {
            [pscustomobject]@{
                name = $_.Name
                allocated_mb = $_.AllocatedBaseSize
                current_use_mb = $_.CurrentUsage
                peak_use_mb = $_.PeakUsage
            }
        })
        dotnet_runtimes = $dotnetRuntimes
        store_wpa_packages = $storePackages
        legacy_wpt_roots = $toolkitRoots
        legacy_wpt_binaries = $legacyBinaries
        exporter_probe = 'Not run by this script. The Store WPAExporter full-trace trial was stopped after private memory rose to about 18.5 GiB; legacy WPT exporters were not run on the ETL.'
        trace_path = $TracePath
    }
}

if (-not (Test-Path -LiteralPath $TracePath -PathType Leaf)) {
    throw "ETL not found: $TracePath"
}

$inventory = Get-Inventory
New-Item -ItemType Directory -Path $OutputRoot -Force | Out-Null
$logsRoot = Join-Path $OutputRoot 'logs'
New-Item -ItemType Directory -Path $logsRoot -Force | Out-Null
$runId = [DateTimeOffset]::UtcNow.ToString('yyyyMMddTHHmmssZ') + '-' + [guid]::NewGuid().ToString('N').Substring(0, 8)
$runLog = Join-Path $logsRoot "$runId-inventory.json"
$runResultLog = Join-Path $logsRoot "$runId-result.json"

$sourceBefore = Get-Item -LiteralPath $TracePath
$inventory | Add-Member -NotePropertyName source_size_bytes -NotePropertyValue $sourceBefore.Length
$inventory | Add-Member -NotePropertyName source_last_write_utc -NotePropertyValue $sourceBefore.LastWriteTimeUtc.ToString('O')
$inventory | ConvertTo-Json -Depth 8 | Set-Content -LiteralPath $runLog -Encoding utf8
Write-Output "Inventory written: $runLog"

if ($InventoryOnly) {
    Write-Output "Inventory written: $runLog"
    return
}

$extractor = Get-BinaryInfo $ExtractorPath
if ($null -eq $extractor) { throw "Extractor executable not found: $ExtractorPath" }
if (-not ($inventory.dotnet_runtimes | Where-Object { $_ -match '^Microsoft\.NETCore\.App 8\.' })) {
    throw 'Microsoft.NETCore.App 8.x runtime was not found; the framework-dependent extractor will not be launched.'
}

$currentMemory = Get-CimInstance Win32_OperatingSystem
$availableBytes = [int64]$currentMemory.FreePhysicalMemory * 1KB
$availableCommitBytes = [int64]$currentMemory.FreeVirtualMemory * 1KB
$minimumBytes = [int64]($MinAvailableRamGB * 1GB)
$startBytes = [int64]($StartAvailableRamGB * 1GB)
$minimumCommitBytes = [int64]($MinAvailableCommitGB * 1GB)
$startCommitBytes = [int64]($StartAvailableCommitGB * 1GB)
if ($availableBytes -lt $startBytes) {
    throw "Safety preflight stopped extraction: available RAM is $([math]::Round($availableBytes / 1GB, 1)) GiB; start threshold is $StartAvailableRamGB GiB. The extractor was not launched."
}
if ($availableCommitBytes -lt $startCommitBytes) {
    throw "Safety preflight stopped extraction: available commit/pagefile is $([math]::Round($availableCommitBytes / 1GB, 1)) GiB; start threshold is $StartAvailableCommitGB GiB. The extractor was not launched."
}

$runData = Join-Path $OutputRoot "raw-$runId"
$extractLog = Join-Path $logsRoot "$runId-extractor.log"
$stdoutLog = Join-Path $logsRoot "$runId-stdout.txt"
$stderrLog = Join-Path $logsRoot "$runId-stderr.txt"
$null = New-Item -ItemType Directory -Path $runData
$extractArgs = '"{0}" "{1}" --target-exe Client-Win64-Shipping.exe --max-private-memory-gb {2} --min-available-ram-gb {3} --min-available-commit-gb {4}' -f `
    $TracePath, $runData,
    $MaxPrivateMemoryGB.ToString([Globalization.CultureInfo]::InvariantCulture),
    $MinAvailableRamGB.ToString([Globalization.CultureInfo]::InvariantCulture),
    $MinAvailableCommitGB.ToString([Globalization.CultureInfo]::InvariantCulture)

try {
    $process = Start-Process -FilePath $ExtractorPath -ArgumentList $extractArgs -PassThru -Wait -NoNewWindow -RedirectStandardOutput $stdoutLog -RedirectStandardError $stderrLog
    $exitCode = $process.ExitCode
    @(
        if (Test-Path -LiteralPath $stdoutLog) { Get-Content -LiteralPath $stdoutLog }
        if (Test-Path -LiteralPath $stderrLog) { Get-Content -LiteralPath $stderrLog }
    ) | Set-Content -LiteralPath $extractLog -Encoding utf8
    $sourceAfter = Get-Item -LiteralPath $TracePath
    $sourceUnchanged = $sourceBefore.Length -eq $sourceAfter.Length -and $sourceBefore.LastWriteTimeUtc -eq $sourceAfter.LastWriteTimeUtc
    $result = [pscustomobject]@{
        run_id = $runId
        exit_code = $exitCode
        source_unchanged = $sourceUnchanged
        source_size_bytes = $sourceAfter.Length
        source_last_write_utc = $sourceAfter.LastWriteTimeUtc.ToString('O')
        extractor_log = $extractLog
        raw_directory = if ($exitCode -eq 0 -and $sourceUnchanged) { $runData } else { $null }
    }
    $result | ConvertTo-Json -Depth 4 | Set-Content -LiteralPath $runResultLog -Encoding utf8

    if ($exitCode -ne 0 -or -not $sourceUnchanged) {
        Remove-Item -LiteralPath $runData -Recurse -Force -ErrorAction SilentlyContinue
        Write-Output "Extractor log: $extractLog"
        Write-Output "Result: $runResultLog"
        if (-not $sourceUnchanged) { throw 'ETL size or last-write time changed during extraction; output was removed.' }
        throw "Extractor exited with code $exitCode. Partial output was removed; logs remain in $logsRoot."
    }

    Write-Output "Extraction complete: $runData"
    Write-Output "Extractor log: $extractLog"
    Write-Output "Result: $runResultLog"
} catch {
    if (Test-Path -LiteralPath $runData) {
        Remove-Item -LiteralPath $runData -Recurse -Force -ErrorAction SilentlyContinue
    }
    throw
}
