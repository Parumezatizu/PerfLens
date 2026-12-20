[CmdletBinding()]
param(
    [string]$QtDir = "",
    [string]$MingwBin = "",
    [string]$CMake = "",
    [string]$Ninja = "",
    [string]$Python = "python",
    [string]$BuildDir = "",
    [string]$DeployDir = "",
    [switch]$SkipStubs,
    [switch]$SkipBuild
)

$ErrorActionPreference = "Stop"
$RepoRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$NativeDir = $PSScriptRoot
if (-not $BuildDir) { $BuildDir = Join-Path $NativeDir "build-win" }
if (-not $DeployDir) { $DeployDir = Join-Path $NativeDir "deploy" }

function Find-FirstFile([string[]]$patterns) {
    foreach ($pattern in $patterns) {
        $matches = Get-ChildItem -Path $pattern -File -ErrorAction SilentlyContinue |
            Select-Object -First 1
        if ($matches) { return $matches.FullName }
    }
    return $null
}

if (-not $QtDir) {
    $candidate = Join-Path $env:USERPROFILE "Qt\6.10.3\llvm-mingw_64"
    if (Test-Path -LiteralPath $candidate) {
        $QtDir = $candidate
    } else {
        $found = Get-ChildItem (Join-Path $env:USERPROFILE "Qt") -Directory -ErrorAction SilentlyContinue |
            Where-Object { $_.Name -like "*llvm-mingw*" } |
            Select-Object -Last 1
        if ($found) { $QtDir = $found.FullName }
    }
}
if (-not $QtDir -or -not (Test-Path -LiteralPath (Join-Path $QtDir "bin\windeployqt.exe"))) {
    throw "Qt 6 llvm-mingw was not found. Pass -QtDir <path to llvm-mingw_64>."
}
$QtDir = (Resolve-Path -LiteralPath $QtDir).Path

if (-not $MingwBin) {
    $candidate = Join-Path $env:USERPROFILE "Tools\Tools\llvm-mingw2217_64\bin"
    if (Test-Path -LiteralPath $candidate) {
        $MingwBin = $candidate
    } else {
        $compiler = Get-Command "x86_64-w64-mingw32-g++.exe" -ErrorAction SilentlyContinue
        if ($compiler) { $MingwBin = Split-Path -Parent $compiler.Source }
    }
}
if (-not $MingwBin -or -not (Test-Path -LiteralPath (Join-Path $MingwBin "x86_64-w64-mingw32-g++.exe"))) {
    throw "llvm-mingw x86_64-w64-mingw32-g++.exe was not found. Pass -MingwBin <bin directory>."
}
$MingwBin = (Resolve-Path -LiteralPath $MingwBin).Path

if (-not $CMake) {
    $command = Get-Command "cmake.exe" -ErrorAction SilentlyContinue
    if ($command) { $CMake = $command.Source }
}
if (-not $CMake) {
    $CMake = Find-FirstFile @(
        (Join-Path $env:LOCALAPPDATA "Python\*\Lib\site-packages\cmake\data\bin\cmake.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python*\Scripts\cmake.exe"),
        (Join-Path $env:USERPROFILE "AppData\Roaming\Python\Python*\Scripts\cmake.exe")
    )
}
if (-not $CMake -or -not (Test-Path -LiteralPath $CMake)) {
    throw "cmake.exe was not found. Pass -CMake <path>."
}

if (-not $Ninja) {
    $command = Get-Command "ninja.exe" -ErrorAction SilentlyContinue
    if ($command) { $Ninja = $command.Source }
}
if (-not $Ninja) {
    $Ninja = Find-FirstFile @(
        (Join-Path $env:APPDATA "Python\Python*\Scripts\ninja.exe"),
        (Join-Path $env:LOCALAPPDATA "Programs\Python\Python*\Scripts\ninja.exe")
    )
}
if (-not $Ninja -or -not (Test-Path -LiteralPath $Ninja)) {
    throw "ninja.exe was not found. Pass -Ninja <path>."
}

$env:PATH = "$QtDir\bin;$MingwBin;" + $env:PATH
$compiler = Join-Path $MingwBin "x86_64-w64-mingw32-g++.exe"

if (-not $SkipStubs) {
    Write-Host "Regenerating native/stubs_generated.h ..."
    $stubs = Join-Path $NativeDir "stubs_generated.h"
    $temp = [IO.Path]::GetTempFileName()
    try {
        $process = Start-Process -FilePath $Python -ArgumentList @((Join-Path $NativeDir "generate_stubs.py")) `
            -NoNewWindow -Wait -PassThru -RedirectStandardOutput $temp
        if ($process.ExitCode -ne 0) {
            throw "generate_stubs.py failed with exit code $($process.ExitCode)."
        }
        Copy-Item -LiteralPath $temp -Destination $stubs -Force
    } finally {
        Remove-Item -LiteralPath $temp -Force -ErrorAction SilentlyContinue
    }
}

if (-not $SkipBuild) {
    if (Test-Path -LiteralPath $BuildDir) {
        Remove-Item -LiteralPath $BuildDir -Recurse -Force
    }
    Write-Host "Configuring native P0 spike ..."
    & $CMake -S $NativeDir -B $BuildDir -G Ninja `
        "-DCMAKE_PREFIX_PATH=$QtDir" `
        "-DCMAKE_CXX_COMPILER=$compiler" `
        "-DCMAKE_MAKE_PROGRAM=$Ninja" `
        "-DCMAKE_BUILD_TYPE=Release"
    if ($LASTEXITCODE -ne 0) { throw "CMake configure failed." }
    Write-Host "Building native P0 spike ..."
    & $CMake --build $BuildDir
    if ($LASTEXITCODE -ne 0) { throw "CMake build failed." }
}

$builtExe = Join-Path $BuildDir "perflens-spike.exe"
if (-not (Test-Path -LiteralPath $builtExe)) {
    throw "The native spike executable was not produced: $builtExe"
}

if (Test-Path -LiteralPath $DeployDir) {
    Remove-Item -LiteralPath $DeployDir -Recurse -Force
}
New-Item -ItemType Directory -Path $DeployDir | Out-Null
$deployExe = Join-Path $DeployDir "perflens-spike.exe"
Copy-Item -LiteralPath $builtExe -Destination $deployExe

Write-Host "Running windeployqt ..."
$wdOut = Join-Path $env:TEMP "perflens-native-windeployqt.out.log"
$wdErr = Join-Path $env:TEMP "perflens-native-windeployqt.err.log"
$wd = Join-Path $QtDir "bin\windeployqt.exe"
$wdProcess = Start-Process -FilePath $wd -ArgumentList @(
    "--qmldir", (Join-Path $RepoRoot "qml"), "--dir", $DeployDir, $deployExe
) -NoNewWindow -Wait -PassThru -RedirectStandardOutput $wdOut -RedirectStandardError $wdErr
if ($wdProcess.ExitCode -ne 0) {
    Get-Content -LiteralPath $wdOut -ErrorAction SilentlyContinue | Select-Object -Last 20
    Get-Content -LiteralPath $wdErr -ErrorAction SilentlyContinue | Select-Object -Last 20
    throw "windeployqt failed with exit code $($wdProcess.ExitCode)."
}

$deployQml = Join-Path $DeployDir "qml"
if (-not (Test-Path -LiteralPath $deployQml)) {
    throw "windeployqt did not create the bundled qml directory: $deployQml"
}
Copy-Item -Path (Join-Path $RepoRoot "qml\*.qml") -Destination $deployQml -Force

# Headless smoke needs the offscreen platform plugin alongside qwindows.
$offscreen = Join-Path $QtDir "plugins\platforms\qoffscreen.dll"
if (Test-Path -LiteralPath $offscreen) {
    Copy-Item -LiteralPath $offscreen -Destination (Join-Path $DeployDir "platforms\qoffscreen.dll") -Force
}

$sizeBytes = (Get-ChildItem -LiteralPath $DeployDir -Recurse -File |
    Measure-Object -Property Length -Sum).Sum
$sizeMiB = [math]::Round($sizeBytes / 1MB, 2)

Write-Host "Verifying standalone launch with a clean PATH ..."
$smokeOut = Join-Path $env:TEMP "perflens-native-smoke.out.log"
$smokeErr = Join-Path $env:TEMP "perflens-native-smoke.err.log"
$oldPath = $env:PATH
$oldPlatform = $env:QT_QPA_PLATFORM
$oldExitEarly = $env:SPIKE_EXIT_EARLY
$smokeProcess = $null
try {
    $env:PATH = "$env:SystemRoot\System32;$env:SystemRoot"
    $env:QT_QPA_PLATFORM = "offscreen"
    $env:SPIKE_EXIT_EARLY = "1"
    $smokeProcess = Start-Process -FilePath $deployExe `
        -ArgumentList @("`"$(Join-Path $DeployDir 'qml')`"") `
        -WorkingDirectory $DeployDir -NoNewWindow -Wait -PassThru `
        -RedirectStandardOutput $smokeOut -RedirectStandardError $smokeErr
} finally {
    $env:PATH = $oldPath
    if ($null -eq $oldPlatform) { Remove-Item Env:QT_QPA_PLATFORM -ErrorAction SilentlyContinue }
    else { $env:QT_QPA_PLATFORM = $oldPlatform }
    if ($null -eq $oldExitEarly) { Remove-Item Env:SPIKE_EXIT_EARLY -ErrorAction SilentlyContinue }
    else { $env:SPIKE_EXIT_EARLY = $oldExitEarly }
}

$smokeText = (Get-Content -LiteralPath $smokeOut -ErrorAction SilentlyContinue | Out-String).Trim()
if ($smokeProcess.ExitCode -ne 0 -or $smokeText -notmatch "loaded=1") {
    Write-Host $smokeText
    Get-Content -LiteralPath $smokeErr -ErrorAction SilentlyContinue
    throw "Standalone native smoke failed (exit $($smokeProcess.ExitCode))."
}

Write-Host "Native P0 standalone build OK"
Write-Host "  deploy: $DeployDir"
Write-Host "  size:   $sizeMiB MiB"
Write-Host "  smoke:  $smokeText"
