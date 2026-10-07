import subprocess,os,sys,json
from pathlib import Path
BASE=Path(r'C:\PerfLens-E2E\investigation\presentmon-clean-isolation-20261007');ROOT=BASE/'product-clone'
env=os.environ.copy();env['PYTHONUTF8']='1';env.pop('PRESENTMON_DIAG_TRACE_PATH',None)
p=subprocess.run([sys.executable,str(ROOT/'tools'/'windows_e2e'/'run_capture.py'),'--root',str(ROOT),'--output',str(BASE/'product-results'),'--timeout','30'],cwd=ROOT,env=env,capture_output=True,timeout=150)
(BASE/'product-harness.stdout.txt').write_bytes(p.stdout);(BASE/'product-harness.stderr.txt').write_bytes(p.stderr)
print(p.stdout.decode('utf-8',errors='replace'));print(p.stderr.decode('utf-8',errors='replace'),file=sys.stderr);sys.exit(p.returncode)
