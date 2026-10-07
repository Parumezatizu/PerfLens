import json,os,subprocess,sys
from pathlib import Path
BASE=Path(r'C:\PerfLens-E2E\investigation\presentmon-clean-isolation-20261007');ROOT=BASE/'product-clone'
os.environ['PYTHONUTF8']='1';sys.path.insert(0,str(ROOT/'src'));sys.path.insert(0,str(ROOT/'tools'/'windows_e2e'))
from perflens.collector import PresentMonCliCollector
from run_clean_pm_pair import logger
import run_capture
original_stop=PresentMonCliCollector.stop
observations=[]
def stop(self,handle=None,timeout_seconds=10.0):
 name=handle.request.session_name if handle is not None else None
 artifact=original_stop(self,handle,timeout_seconds)
 observations.append({'session_name':name,'forced_termination':artifact.forced_termination,'returncode':artifact.returncode,'logger_after_stop':logger(name)['found'] if name else None})
 return artifact
PresentMonCliCollector.stop=stop
PresentMonCliCollector._creationflags=staticmethod(lambda: subprocess.CREATE_NEW_PROCESS_GROUP|subprocess.CREATE_NO_WINDOW)
report=run_capture.run(ROOT,BASE/'headless-product-results',timeout=30)
checks={'full_e2e':report['pass'],'normal_exit':bool(observations) and all(x['returncode']==0 and not x['forced_termination'] and x['logger_after_stop'] is False for x in observations)}
summary={'report':report,'stop_observations':observations,'flags':'CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP','checks':checks}
(BASE/'headless-product-summary.json').write_text(json.dumps(summary,indent=2),encoding='utf-8');print(json.dumps({'checks':checks,'stop':observations}))
assert all(checks.values())
