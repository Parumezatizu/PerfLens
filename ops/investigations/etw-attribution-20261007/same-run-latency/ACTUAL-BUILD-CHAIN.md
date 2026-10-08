# Actual measured build chain and future rebuild distinction

This is a post-measurement clarification. Original build-record.json, build logs,
and each run's embedded build record remain unchanged. Copies of actual scripts,
record and successful revision2 logs are preserved in this directory.

The measured revision2 binary 881bd5f9e08943f2926caf9dd63f5623a78ffdafc2ebfcb563d17708b54dc3bc
was NOT built by expanding source-input-final.zip or by running build-final.ps1.
Those files were prepared after the measured build as a future reproducibility aid.
Archived actual build scripts are historical evidence, not safe re-execution entry points;
do not replay them against the existing source or record paths.

Actual initial input was source-input.zip, SHA256
ae9a8e4fa7f068b39f6c90c8e7d738d902201e1a70b2ff938d1bb5597d2f3a68.
The `source_archive_sha256` field in the original build-record.json refers to this
initial expansion, not a consolidated final archive. build.ps1 expanded that zip
into C:\PerfLens-E2E\investigation\same-run-latency-20261008\source.
Its first Release build failed because FrameMetrics1 has no cpuStartQpc member.

rebuild.ps1 then copied the corrected CsvOutput.cpp into that existing source tree,
verified the revision1 source manifest, and invoked MSBuild from `source/` with the
retained arguments. This produced revision1 binary SHA256
62b4c6682025b09aeea5d813ddb0a04d2368bda1203156ae273349b56c230d6d.

rebuild-revision2.ps1 then preserved that prior binary/record/log, replaced
PresentMon/CsvOutput.cpp, PresentData/Debug.cpp and PresentData/Debug.hpp in the
same existing `source/` tree, checked ALL final source manifest entries, and
invoked the retained MSBuild executable/arguments from `source/`. This produced
measured revision2 binary SHA256 881bd5f9e08943f2926caf9dd63f5623a78ffdafc2ebfcb563d17708b54dc3bc.
The at-build verified final source manifest SHA256 is
98991df8ef7a3aa66eda6e6e978d1b549209a11c8fcb0b765a6ff6bce3022c30,
recorded by rebuild-revision2.ps1 as final_source_sha256_manifest.

ACTUAL-BUILD-CHAIN.json records actual MSBuild argv, working directory, helper
hashes, per-file initial/revision1/revision2 hashes and binary identities.
source-inputs/ preserves exact bytes of all replacements; the two semantic patches
show their changes with line endings normalized. Reconstructed initial archive
content hashes are explicitly labelled post-measurement, not original manifest
files. Only those three files differ between retained initial zip and final input.

The consolidated source-input-final.zip SHA256 is
475456d91c16b37b277c675bac7b8f86096551f0e1bb3730fdae34c0503712fc.
It was generated AFTER the measured revision2 build. Its 1043 files match the
same final manifest, also checked by the main agent against current Windows source.
It was not expanded by the actual build chain described above.

build-final.ps1 remains unexecuted. Its intended source directory is
source-final-rebuild/ and all FUTURE record/stdout/stderr files now go into
future-build-output/. It rejects an existing source or output directory and
checks the consolidated archive SHA before expansion. It cannot overwrite the
top-level actual build-record.json/build.stdout.txt/build.stderr.txt. The helper's
syntax and paths were reviewed without invoking MSBuild or expanding the archive.
Any future output must be described as a new build, never provenance of the
already measured binary. Current original record bytes remain SHA256
af5af77be0727a463ff807f01afb5da1c38ddfd23b321e4a4fcc06e37bc8c83c.

No product source, bundle, installer or existing ETW peer was modified for this
clarification. External dependency header/MSVC/SDK contents have separate root
package evidence; this supplement does not silently claim those as archive inputs.
