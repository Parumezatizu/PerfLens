import csv,ctypes,hashlib,json,os,subprocess,sys,time,uuid
from pathlib import Path
BASE=Path(r'C:\PerfLens-E2E\investigation\presentmon-clean-isolation-20261007')
sys.path.insert(0,str(BASE/'stop-validation-src'/'src'))
from perflens.windows_presentmon import WindowsPresentMonStopAdapter
from perflens.collector import PresentMonCliCollector,CaptureRequest
from perflens.processes import ProcessIdentity
from run_clean_pm_pair import logger,XPERF
out=BASE/('stop-validation-'+uuid.uuid4().hex[:8]);out.mkdir();records=[]
peers_before={name:logger(name)['found'] for name in ['20261005T150227Z_dwm.exe_b41992e7','RSXTraceSession']}
for variant in ['bundled']:
 exe=(Path(r'C:\PerfLens-E2E\project\src\perflens\components\presentmon\PresentMon.exe') if variant=='bundled' else BASE/variant/'PresentMon'/'build'/'Release'/'PresentMon-2.5.1-x64.exe')
 if variant=='bundled' and hashlib.sha256(exe.read_bytes()).hexdigest()!='9bec3083069f58f911e6a512f4806db51a27bd096103087bc1d05ef54c80a191':raise RuntimeError('Bundled hash mismatch')
 name='PerfLensHeadlessStop_'+uuid.uuid4().hex
 if logger(name)['found']:raise RuntimeError('collision')
 child=None;created=False
 record={'variant':variant,'name':name,'flags':'CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP','started_utc':time.time()}
 class RecordingAdapter(WindowsPresentMonStopAdapter):
  def request_stop(self,proc):
   value=super().request_stop(proc);record['window_stop_accepted']=value;return value
 def headless(*args,**kwargs):
  kwargs['creationflags']=subprocess.CREATE_NO_WINDOW|subprocess.CREATE_NEW_PROCESS_GROUP
  return subprocess.Popen(*args,**kwargs)
 collector=PresentMonCliCollector(exe,popen_factory=headless,stop_adapter=RecordingAdapter())
 try:
  request=CaptureRequest(ProcessIdentity(pid=os.getpid(),name='python.exe'),out/(variant+'.csv'),terminate_on_process_exit=False,session_name=name)
  handle=collector.start(request);child=handle.process
  until=time.monotonic()+5
  while time.monotonic()<until:
   if logger(name)['found']:created=True;break
   if child.poll() is not None:break
   time.sleep(.1)
  record['started_logger']=created;record['child_pid']=child.pid
  time.sleep(1)
  before=time.monotonic();artifact=collector.stop(handle);record['stop_seconds']=time.monotonic()-before
  record['child_exit']=child.returncode;record['logger_after_normal_stop']=logger(name)['found'];record['stderr']=artifact.stderr;record['forced_termination']=artifact.forced_termination
 finally:
  if child is not None and child.poll() is None:child.kill();child.wait(timeout=10)
  if created and logger(name)['found']:
   record['fallback_probe_cleanup_rc']=subprocess.run([str(XPERF),'-stop',name],capture_output=True,timeout=30).returncode
  record['logger_after_cleanup']=logger(name)['found'];records.append(record)
source=Path(r'C:\PerfLens-E2E\investigation\20261006T040431Z_graphics_5ddd01d1\presentmon_graphics.etl');replays=[]
for variant in ['bundled']:
 exe=(Path(r'C:\PerfLens-E2E\project\src\perflens\components\presentmon\PresentMon.exe') if variant=='bundled' else BASE/variant/'PresentMon'/'build'/'Release'/'PresentMon-2.5.1-x64.exe')
 if variant=='bundled' and hashlib.sha256(exe.read_bytes()).hexdigest()!='9bec3083069f58f911e6a512f4806db51a27bd096103087bc1d05ef54c80a191':raise RuntimeError('Bundled hash mismatch')
 dest=out/(variant+'-offline.csv')
 p=subprocess.run([str(exe),'--etl_file',str(source),'--process_id','27880','--output_file',str(dest),'--qpc_time','--v2_metrics','--no_console_stats'],capture_output=True,timeout=45)
 data=dest.read_bytes();encoding='utf-16' if data.startswith(b'\xff\xfe') else 'utf-8-sig'
 with dest.open(encoding=encoding,newline='') as f:rows=list(csv.DictReader(f))
 replays.append({'variant':variant,'rc':p.returncode,'rows':len(rows),'csv_sha256':hashlib.sha256(data).hexdigest(),'stderr':p.stderr.decode(errors='replace')})
report={'directory':str(out),'peers_before':peers_before,'peers_after':{name:logger(name)['found'] for name in peers_before},'stop_runs':records,'offline_etl':str(source),'offline_etl_sha256':hashlib.sha256(source.read_bytes()).hexdigest(),'replays':replays}
(out/'report.json').write_text(json.dumps(report,indent=2),encoding='utf-8');print(json.dumps(report,indent=2))
assert all(r.get('window_stop_accepted') and r['child_exit']==0 and not r['forced_termination'] and not r['logger_after_normal_stop'] for r in records)
assert all(r['rc']==0 and r['rows']>0 for r in replays)
