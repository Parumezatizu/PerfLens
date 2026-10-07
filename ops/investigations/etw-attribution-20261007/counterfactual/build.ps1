$ErrorActionPreference='Stop'
$base='C:\PerfLens-E2E\investigation\orphan-counterfactual-20261008'
$vcvars='C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools\VC\Auxiliary\Build\vcvars64.bat'
$command='"'+$vcvars+'" && cl.exe /nologo /std:c++17 /EHsc /W4 /DUNICODE /D_UNICODE "'+$base+'\trace_gate.cpp" /Fe:"'+$base+'\trace_gate.exe" /Fo:"'+$base+'\trace_gate.obj" /link advapi32.lib pdh.lib ole32.lib'
& cmd.exe /d /s /c $command
exit $LASTEXITCODE
