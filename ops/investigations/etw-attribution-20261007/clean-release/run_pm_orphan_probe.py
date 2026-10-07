import json,os,subprocess,time,uuid
from datetime import datetime,timezone
from pathlib import Path
from run_clean_pm_pair import logger,BASE,XPERF
name='PerfLensOwnedOrphanProbe_'+uuid.uuid4().hex
exe=BASE/'independent'/'PresentMon'/'build'/'Release'/'PresentMon-2.5.1-x64.exe'
def count():
 p=subprocess.run(['powershell.exe','-NoProfile','-Command',"$ErrorActionPreference='Stop'; Get-Counter -Counter '\\Event Tracing for Windows Session("+name+")\\Number of Real-Time Consumers' | ForEach-Object { $_.CounterSamples | Select-Object CookedValue,RawValue,Status } | ConvertTo-Json"],capture_output=True,timeout=15)
 return {'rc':p.returncode,'stdout':p.stdout.decode(errors='replace'),'stderr':p.stderr.decode(errors='replace')}
def main():
 before=logger(name)
 if before['found']:raise RuntimeError('Refusing existing session collision')
 record={'started_utc':datetime.now(timezone.utc).isoformat(),'session_name':name,'before':before};pm=None;created=False
 try:
  cmd=[str(exe),'--process_id',str(os.getpid()),'--no_csv','--no_console_stats','--session_name',name,'--timed','5','--terminate_after_timed'];record['command']=cmd
  pm=subprocess.Popen(cmd,stdout=subprocess.DEVNULL,stderr=subprocess.PIPE)
  deadline=time.monotonic()+3
  while time.monotonic()<deadline and pm.poll() is None:
   state=logger(name)
   if state['found']:created=True;break
   time.sleep(.1)
  if not created:raise RuntimeError('New child did not create diagnostic logger')
  record['during']=state;record['consumer_before_kill']=count();record['owned_child_pid']=pm.pid
  pm.kill();_,err=pm.communicate(timeout=10);record['child_returncode']=pm.returncode;record['stderr']=err.decode(errors='replace');time.sleep(.25)
  record['after_kill']=logger(name)
  if record['after_kill']['found']:record['consumer_after_kill']=count()
 finally:
  if pm is not None and pm.poll() is None:pm.kill();pm.communicate(timeout=10)
  if created and logger(name)['found']:
   cleanup=subprocess.run([str(XPERF),'-stop',name],capture_output=True,timeout=30);record['owned_cleanup']={'rc':cleanup.returncode,'stdout':cleanup.stdout.decode(errors='replace'),'stderr':cleanup.stderr.decode(errors='replace')}
  record['after_cleanup']=logger(name);record['completed_utc']=datetime.now(timezone.utc).isoformat()
  (BASE/'owned-orphan-probe.json').write_text(json.dumps(record,indent=2),encoding='utf-8');print(json.dumps(record,indent=2))
if __name__=='__main__':main()
