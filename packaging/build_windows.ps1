[CmdletBinding()]
param(
    [Parameter()]
    [string]$PythonCommand = "python",

    [Parameter()]
    [string]$InnoCompiler = "",

    [Parameter()]
    [ValidateSet("product", "developer")]
    [string]$Edition = "product",

    [Parameter()]
    [switch]$RunTests,

    [Parameter()]
    [switch]$BuildInstaller
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version Latest

$IncludeTraceProcessing = $env:PERFLENS_INCLUDE_TRACEPROCESSING -eq "1"
if ($IncludeTraceProcessing -and $Edition -ne "developer") {
    throw "PERFLENS_INCLUDE_TRACEPROCESSING=1 is only allowed with -Edition developer."
}
if ($IncludeTraceProcessing -and $BuildInstaller) {
    throw "-BuildInstaller is not allowed with PERFLENS_INCLUDE_TRACEPROCESSING=1. TraceProcessing developer bundles are not redistributable."
}
$env:PERFLENS_EDITION = $Edition

if ([System.Environment]::OSVersion.Platform -ne [System.PlatformID]::Win32NT) {
    throw "This script must be run on Windows. PyInstaller does not cross-compile Windows executables."
}

$RepositoryRoot = (Resolve-Path (Join-Path $PSScriptRoot "..")).Path
$SpecFile = Join-Path $RepositoryRoot "packaging\PerfLens.spec"
$BuildRequirements = Join-Path $RepositoryRoot "packaging\requirements-build.txt"
$Validator = Join-Path $RepositoryRoot "packaging\validate_windows_package.py"
$DistributionParent = if ($Edition -eq "developer") {
    Join-Path $RepositoryRoot "dist\windows-developer"
} else {
    Join-Path $RepositoryRoot "dist\windows"
}
$ApplicationDirectoryName = if ($Edition -eq "developer") { "PerfLens-Developer" } else { "PerfLens" }
$ApplicationDistribution = Join-Path $DistributionParent $ApplicationDirectoryName
$WorkPath = Join-Path $RepositoryRoot "build\windows"
$InstallerScript = if ($Edition -eq "developer") {
    Join-Path $RepositoryRoot "packaging\installer\PerfLens-Developer.iss"
} else {
    Join-Path $RepositoryRoot "packaging\installer\PerfLens.iss"
}
$InstallerOutput = if ($Edition -eq "developer") {
    Join-Path $RepositoryRoot "dist\installer\PerfLens-Developer-Setup-0.3.0.exe"
} else {
    Join-Path $RepositoryRoot "dist\installer\PerfLens-Setup-0.3.0.exe"
}

if (-not (Test-Path -LiteralPath $SpecFile -PathType Leaf)) {
    throw "PyInstaller spec file was not found: $SpecFile"
}
if ($IncludeTraceProcessing) {
    Write-Warning "PERFLENS_INCLUDE_TRACEPROCESSING=1: building a developer-only TraceProcessing bundle at $ApplicationDistribution. Installer creation is prohibited."
} else {
    Write-Host "Building edition: $Edition"
}
if (-not (Test-Path -LiteralPath $BuildRequirements -PathType Leaf)) {
    throw "Build requirements were not found: $BuildRequirements"
}

Write-Host "Using Python: $PythonCommand"
& $PythonCommand --version
if ($LASTEXITCODE -ne 0) {
    throw "The selected Python command could not be executed: $PythonCommand"
}

Write-Host "Installing the pinned packaging toolchain..."
& $PythonCommand -m pip install --requirement $BuildRequirements
if ($LASTEXITCODE -ne 0) {
    throw "Installing the packaging toolchain failed."
}

if ($RunTests) {
    Write-Host "Running the project test suite..."
    & $PythonCommand -m pytest -q
    if ($LASTEXITCODE -ne 0) {
        throw "The test suite failed."
    }
}

Write-Host "Building the PyInstaller onedir bundle..."
& $PythonCommand -m PyInstaller `
    --clean `
    --noconfirm `
    --distpath $DistributionParent `
    --workpath $WorkPath `
    $SpecFile
if ($LASTEXITCODE -ne 0) {
    throw "PyInstaller failed."
}

if (-not (Test-Path -LiteralPath (Join-Path $ApplicationDistribution "PerfLens.exe") -PathType Leaf)) {
    throw "The expected bundled executable was not created: $ApplicationDistribution\PerfLens.exe"
}

Write-Host "Stamping the actual build toolchain versions..."
& $PythonCommand -B (Join-Path $RepositoryRoot "packaging\stamp_build_info.py") $ApplicationDistribution
if ($LASTEXITCODE -ne 0) {
    throw "Stamping build-info.json failed."
}

Write-Host "Verifying the executable bundle and PresentMon notices..."
$ValidationArguments = @("--dist", $ApplicationDistribution, "--edition", $Edition)
if ($IncludeTraceProcessing) {
    $ValidationArguments += "--developer-build"
}
& $PythonCommand -B $Validator @ValidationArguments
if ($LASTEXITCODE -ne 0) {
    throw "The bundled application verification failed."
}

if ($BuildInstaller) {
    if (-not (Test-Path -LiteralPath $InstallerScript -PathType Leaf)) {
        throw "Inno Setup script was not found: $InstallerScript"
    }

    $CompilerCandidates = New-Object System.Collections.Generic.List[string]
    if ($InnoCompiler) {
        $CompilerCandidates.Add($InnoCompiler)
    }
    foreach ($ProgramFilesRoot in @(${env:ProgramFiles(x86)}, ${env:ProgramFiles})) {
        if ($ProgramFilesRoot) {
            $CompilerCandidates.Add((Join-Path $ProgramFilesRoot "Inno Setup 6\ISCC.exe"))
        }
    }
    $ResolvedCompiler = $CompilerCandidates |
        Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } |
        Select-Object -First 1
    if (-not $ResolvedCompiler) {
        throw "ISCC.exe was not found. Install Inno Setup 6 or pass -InnoCompiler."
    }

    Write-Host "Building the Inno Setup installer with: $ResolvedCompiler"
    & $ResolvedCompiler $InstallerScript
    if ($LASTEXITCODE -ne 0) {
        throw "Inno Setup compilation failed."
    }
    if (-not (Test-Path -LiteralPath $InstallerOutput -PathType Leaf)) {
        throw "The expected installer was not created: $InstallerOutput"
    }
    Write-Host "Installer created: $InstallerOutput"
}

Write-Host "Windows packaging completed: $(Join-Path $ApplicationDistribution 'PerfLens.exe')"
