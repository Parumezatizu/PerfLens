# Candidate verification report

Status: **candidate-stage-not-release-ready**.

- candidate_sha256: pass
- preserved_original_notices: pass
- captured_base64_files_and_build_logs_sha256: pass
- one_normalized_source_change: pass
- cereal47_header_checksums_match_installed_spdx: pass
- header_input_counts853: {'boost': 787, 'cereal': 47, 'cli': 16, 'concurrentqueue': 3}
- spdx23_official_schema: pass

The main-agent Windows E2E evidence is retained in evidence; this staging run did not launch PresentMon.
Original notices, changed source and candidate bytes were freshly checked. The full1043-file source proof is inherited evidence, not a fresh stage check.

## Remaining gates

**runtime-redistribution (unknown)**: /MT and linker read inputs establish static CRT participation. Exact MSVC/UCRT redistribution terms, original notices, and redistribution approval were not captured; source-available permissive dependency notices do not cover Microsoft runtime rights.

**retained-binary-attribution (unknown)**: Compiler read logs prove inputs, not which template code survives /GL /LTCG /OPT:REF /OPT:ICF. No link map/object symbol attribution. Boost notices were obtained for boost-headers and boost-asio only; all 787 headers have SHA256 but complete per-module author/license exceptions remain to be audited.

**reproducible-source-inputs (partial)**: Prior main proof records all1043 tracked upstream files matching the archive and one normalized flag change. This stage freshly validates the changed file and installed headers, not the entire source archive. The external include root belongs to another investigation checkout, not a self-contained locked source build. Complete source archive/tool binaries are not included.

**signature-policy (unknown)**: Candidate Get-AuthenticodeSignature is verified NotSigned, signer null. Project instructions require signature verification but do not require Signed status or separate approval for this stage. Public-release signing policy is not defined here; packaged behavior is unverified. Any future signing changes bytes and requires rehashing all product pins.

**os-compatibility (unknown)**: IndependentSession supports Windows8.1+, but candidate has ordinary KERNEL32 SetThreadDescription import, as does the existing bundle. Microsoft documents Windows10 1607/Server2016 support via KernelBase dynamic linking only. No exact lowest full-binary OS build has been tested or declared; no new product floor is assigned here.

**product-integration (pending)**: No product replacement or trust-pin change. bundle.py, installer PerfLens.iss, validator, manifest and packaged notices/SBOM must be reconciled together after review. Installer/clean-machine workflow and packaged E2E require main verification.
