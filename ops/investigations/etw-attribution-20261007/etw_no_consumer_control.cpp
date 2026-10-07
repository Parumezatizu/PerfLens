#define WIN32_LEAN_AND_MEAN
#include <windows.h>
#include <evntrace.h>
#include <evntprov.h>
#include <cstdio>
#include <cstddef>
#include <cwchar>
#include <vector>
const GUID provider={0x78239aba,0x40b4,0x43c1,{0xa5,0xf2,0x0b,0x15,0x30,0x42,0x91,0x27}};
struct Props {EVENT_TRACE_PROPERTIES p; wchar_t name[128]; wchar_t file[MAX_PATH];};
struct Session {TRACEHANDLE h=0; Props d{}; bool started=false;};
ULONG control(Session& s,ULONG op){Props p{};p.p.Wnode.BufferSize=sizeof(p);p.p.LoggerNameOffset=offsetof(Props,name);p.p.LogFileNameOffset=offsetof(Props,file);auto rc=ControlTraceW(s.h,s.d.name,&p.p,op);if(op==EVENT_TRACE_CONTROL_QUERY)printf("query name=%ls rc=%lu actual_buffer_kb=%lu events_lost=%lu free=%lu buffers=%lu\n",s.d.name,rc,p.p.BufferSize,p.p.EventsLost,p.p.FreeBuffers,p.p.NumberOfBuffers);return rc;}
int wmain(int argc,wchar_t** argv){
 if(argc!=2)return 2;
 Session sessions[3]; const wchar_t* labels[]={L"Small",L"HealthyStandard",L"HealthyIndependent"};int result=0;
 for(int i=0;i<3;++i){auto& s=sessions[i];auto& p=s.d.p;p.Wnode.BufferSize=sizeof(s.d);p.Wnode.Flags=WNODE_FLAG_TRACED_GUID;p.Wnode.ClientContext=2;p.BufferSize=128;p.MinimumBuffers=i==0?2:32;p.MaximumBuffers=i==0?2:64;p.MaximumFileSize=i==0?1:0;p.FlushTimer=1;p.LogFileMode=(i==0?EVENT_TRACE_REAL_TIME_MODE:EVENT_TRACE_FILE_MODE_SEQUENTIAL)|(i==2?EVENT_TRACE_INDEPENDENT_SESSION_MODE:0);p.LoggerNameOffset=offsetof(Props,name);p.LogFileNameOffset=offsetof(Props,file);swprintf_s(s.d.name,L"PerfLensNoConsumerControl20261007%s",labels[i]);swprintf_s(s.d.file,L"%s\\%s.etl",argv[1],labels[i]);auto rc=StartTraceW(&s.h,s.d.name,&p);printf("start name=%ls rc=%lu\n",s.d.name,rc);if(rc){result=10;break;}s.started=true;rc=EnableTraceEx2(s.h,&provider,EVENT_CONTROL_CODE_ENABLE_PROVIDER,5,1,0,0,nullptr);printf("enable name=%ls rc=%lu\n",s.d.name,rc);if(rc){result=11;break;}control(s,EVENT_TRACE_CONTROL_QUERY);}
 REGHANDLE registration=0;
 if(result==0){auto rc=EventRegister(&provider,nullptr,nullptr,&registration);printf("register rc=%lu\n",rc);if(rc)result=12;}
 if(result==0){std::vector<unsigned char> bytes(32768,0x51);EVENT_DATA_DESCRIPTOR data{};EventDataDescCreate(&data,bytes.data(),static_cast<ULONG>(bytes.size()));EVENT_DESCRIPTOR event{};event.Level=4;event.Keyword=1;
 for(int phase=0;phase<2;++phase){event.Id=static_cast<USHORT>(901+phase);if(phase==1){auto rc=EnableTraceEx2(sessions[0].h,&provider,EVENT_CONTROL_CODE_DISABLE_PROVIDER,0,0,0,0,nullptr);printf("disable_small rc=%lu\n",rc);if(rc){result=13;break;}}
 for(int n=0;n<(phase==0?256:16);++n){auto rc=EventWrite(registration,&event,1,&data);printf("write phase=%d index=%d rc=%lu\n",phase,n,rc);Sleep(1);}Sleep(1100);for(auto& s:sessions)control(s,EVENT_TRACE_CONTROL_QUERY);}}
 if(registration)EventUnregister(registration);
 for(auto& s:sessions)if(s.started){auto rc=control(s,EVENT_TRACE_CONTROL_STOP);printf("stop name=%ls rc=%lu\n",s.d.name,rc);if(rc)result=14;}
 return result;
}
