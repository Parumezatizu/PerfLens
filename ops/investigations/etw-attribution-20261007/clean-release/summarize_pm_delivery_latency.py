import csv,hashlib,json,statistics,sys
from pathlib import Path
path=Path(sys.argv[1]);pid=int(sys.argv[2]);stages={};frequency=None
with path.open(encoding='utf-8-sig') as f:
 lines=[]
 for line in f:
  if line.startswith('#qpc_frequency='):frequency=int(line.split('=',1)[1])
  if not line.startswith('#'):lines.append(line)
for row in csv.DictReader(lines,delimiter='\t'):
 if int(row['pid'])!=pid:continue
 stage=int(row['stage'])
 if stage==1 and (int(row['event_id'])!=42 or row['provider_guid'].lower()!='{ca11c036-0102-4a2d-a6ad-f03cfed5d3c9}'):continue
 if stage not in (1,17,18):continue
 key=(pid,int(row['source_timestamp']));stages.setdefault(key,{}).setdefault(stage,int(row['observed_qpc']))
assert frequency and frequency>0
values={'source_to_callback':[],'callback_to_csv_end':[],'csv_write':[]}
for key,item in stages.items():
 if 1 in item:values['source_to_callback'].append((item[1]-key[1])*1000/frequency)
 if 1 in item and 18 in item:values['callback_to_csv_end'].append((item[18]-item[1])*1000/frequency)
 if 17 in item and 18 in item:values['csv_write'].append((item[18]-item[17])*1000/frequency)
result={'input_sha256':hashlib.sha256(path.read_bytes()).hexdigest(),'pid':pid,'qpc_frequency':frequency,'units':'ms','first_stage_record_per_present':True,'summary':{k:{'count':len(v),'median':statistics.median(v),'max':max(v)} for k,v in values.items()}}
print(json.dumps(result,indent=2))
