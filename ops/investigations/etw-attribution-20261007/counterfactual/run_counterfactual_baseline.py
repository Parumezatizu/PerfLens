import csv,hashlib,json,os,subprocess,time,uuid
from datetime import datetime,timezone
from pathlib import Path
ROOT=Path(r'C:\PerfLens-E2E\project');BASE=Path(r'C:\PerfLens-E2E\investigation\presentmon-clean-isolation-20261007')
PYTHON=Path(os.environ['LOCALAPPDATA'])/'Python'/'bin'/'python.exe'
XPERF=Path(r'C:\Program Files (x86)\Windows Kits\10\Windows Performance Toolkit\xperf.exe')
def logger(name):
 p=subprocess.run([str(XPERF),'-loggers'],capture_output=True,timeout=30);text=p.stdout.decode(errors='replace')
 if p.returncode != 0:raise RuntimeError('xperf logger query failed: '+str(p.returncode))
 import re
 for block in re.split(r'(?m)(?=^Logger Name\s*:)',text):
  m=re.search(r'(?m)^Logger Name\s*:\s*(.+)$',block)
  if m and m.group(1).strip().casefold()==name.casefold():return {'found':True,'text':block}
 return {'found':False}
def wait(path,process,timeout):
 end=time.monotonic()+timeout
 while not path.exists() and process.poll() is None and time.monotonic()<end:time.sleep(.05)
 if not path.exists():raise RuntimeError('Missing marker '+str(path))
def summary(path,pid):
 data=path.read_bytes();enc='utf-16' if data.startswith(b'\xff\xfe') else 'utf-8-sig'
 with path.open(encoding=enc,newline='',errors='replace') as f:
  reader=csv.DictReader(f);fields=reader.fieldnames or [];rows=list(reader)
  target=[r for r in rows if r.get('ProcessID')==str(pid)]
  vals=[]
  for r in target:
   try:vals.append(float(r.get('FrameTime') or r.get('MsBetweenPresents') or 0))
   except ValueError:pass
 return dict(bytes=len(data),header=fields,rows=len(rows),target_rows=len(target),max_frame_ms=max(vals,default=None),encoding=enc)
def cleanup_owned(work,pm,session,record):
 errors=[]
 for proc in (work,pm):
  try:
   if proc is not None and proc.poll() is None:proc.terminate();proc.wait(timeout=10)
  except Exception as exc:errors.append(str(exc))
 try:
  if logger(session)['found']:
   p=subprocess.run([str(XPERF),'-stop',session],capture_output=True,timeout=30);record['owned_session_cleanup_rc']=p.returncode
   if p.returncode != 0:errors.append('Owned logger stop failed: '+str(p.returncode))
 except Exception as exc:errors.append(str(exc))
 if errors:raise RuntimeError('Owned cleanup incomplete: '+'; '.join(errors))
def signal_and_cleanup(ctrl,work,pm,session,record):
 try:
  (ctrl/'STOP').write_text('stop')
 finally:
  cleanup_owned(work,pm,session,record)
def main():
 out=BASE/('counterfactual_baseline_'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ')+'_'+uuid.uuid4().hex[:6]);out.mkdir();records=[]
 for variant in ['standard1','standard2','standard3','independent']:
  base=out/variant;base.mkdir();ctrl=base/'control';ctrl.mkdir();wout=base/'workload';wout.mkdir();pm=None;work=None
  exe=(ROOT/'src'/'perflens'/'components'/'presentmon'/'PresentMon.exe' if variant.startswith('standard') else BASE/'independent'/'PresentMon'/'build'/'Release'/'PresentMon-2.5.1-x64.exe');session='PerfLensCleanRelease_'+variant+'_'+uuid.uuid4().hex[:6]
  if logger(session)['found']:raise RuntimeError('Session collision')
  if variant.startswith('standard') and hashlib.sha256(exe.read_bytes()).hexdigest()!='9bec3083069f58f911e6a512f4806db51a27bd096103087bc1d05ef54c80a191':raise RuntimeError('Bundled hash mismatch')
  record=dict(variant=variant,session=session,exe=str(exe),sha256=hashlib.sha256(exe.read_bytes()).hexdigest(),started_utc=datetime.now(timezone.utc).isoformat())
  with (base/'workload.log').open('wb') as wl,(base/'stdout.csv').open('wb') as so,(base/'stderr.log').open('wb') as se:
   try:
    work=subprocess.Popen([str(PYTHON),str(ROOT/'tools'/'windows_e2e'/'swapchain_workload.py'),str(ctrl),str(wout)],cwd=ROOT,stdout=wl,stderr=subprocess.STDOUT)
    wait(ctrl/'READY',work,20);pid=json.loads((ctrl/'READY').read_text())['pid'];record['pid']=pid
    cmd=[str(exe),'--process_id',str(pid),'--output_stdout','--qpc_time','--session_name',session,'--no_console_stats','--v2_metrics','--timed','14','--terminate_after_timed'];record['command']=cmd
    pm=subprocess.Popen(cmd,cwd=ROOT,stdout=so,stderr=se)
    end=time.monotonic()+15
    while time.monotonic()<end:
     status=logger(session)
     if status['found'] or pm.poll() is not None:break
     time.sleep(.2)
    if not status['found']:raise RuntimeError('PresentMon logger did not start')
    record['logger_start']=status
    # Allow regular startup synchronization time before target presents; no diagnostic signal is required.
    time.sleep(2);(ctrl/'GO').write_text('go');wait(ctrl/'HITCH_DONE',work,30)
    time.sleep(6);record['logger_end']=logger(session);(ctrl/'STOP').write_text('stop');wait(ctrl/'DONE',work,20)
    record['workload_rc']=work.wait(timeout=5);record['pm_rc']=pm.wait(timeout=20)
   finally:
    signal_and_cleanup(ctrl,work,pm,session,record)
  record['logger_after']=logger(session);record['workload']=json.loads((wout/'workload.json').read_text());record['csv']=summary(base/'stdout.csv',pid);data=(base/'stderr.log').read_bytes();record['stderr']=data.decode('utf-16' if data.startswith((b'\xff\xfe',b'\xfe\xff')) else 'utf-8-sig',errors='replace');records.append(record)
  (out/'report.json').write_text(json.dumps(records,indent=2),encoding='utf-8')
 print(json.dumps({'report':str(out/'report.json'),'runs':[dict(variant=r['variant'],csv=r['csv'],pm_rc=r['pm_rc'],workload=r['workload'],logger_end=r['logger_end']) for r in records]},indent=2))
if __name__=='__main__':main()
