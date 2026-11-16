#!/usr/bin/env bash
set -euo pipefail

SCRIPT_DIR="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)"
PROJECT_FILE="${SCRIPT_DIR}/WprEtlExtractor.csproj"
OUTPUT_DIR="${SCRIPT_DIR}/publish/win-x64"

if ! command -v dotnet >/dev/null 2>&1; then
    echo "dotnet SDK is required to publish the optional ETW extractor." >&2
    exit 2
fi

dotnet publish "${PROJECT_FILE}" \
    --configuration Release \
    --runtime win-x64 \
    --self-contained true \
    --output "${OUTPUT_DIR}" \
    -p:DebugType=None \
    -p:DebugSymbols=false

# NOTE: do NOT add PublishSingleFile here. The extractor resolves its wpt/
# native dependencies relative to its own directory; single-file bundling
# breaks that lookup and extraction fails with ArgumentNullException.

if [[ ! -s "${OUTPUT_DIR}/WprEtlExtractor.exe" ]]; then
    echo "dotnet publish did not produce WprEtlExtractor.exe" >&2
    exit 1
fi

echo "Self-contained Windows extractor staged at ${OUTPUT_DIR}"
echo "It is excluded from releases unless PERFLENS_INCLUDE_TRACEPROCESSING=1 is explicitly set."
echo "Review Microsoft.Windows.EventTracing.Processing.All redistribution terms before packaging it."
