// bridge_rpc.h：Linuxとの受け口（Bridge）：logger.*の登録・セクターの読み出し・命令の実行（FW-2-1、2026-12-13に logger_impl.h から行を順番のまま移した。読み込む順は logger_impl.h のとおり）
static constexpr size_t BRIDGE_STACK_BYTES=4096;
static k_thread_stack_t*bridgeStack=nullptr;  // from the kernel heap in allocateBuffers() (FW-3-1)
static struct k_thread bridgeThread;
static String sectorRead(){
 if(!sectorCursorValid||!sectorBounds(sectorCursor))return String("");
 k_mutex_lock(&spiLock,K_FOREVER);
 int r=sdCmd(17,sdHighCapacity?sectorCursor:sectorCursor*512,1);
 bool ok=r==0&&sdReadData(sdScratch,512);
 sdDone();
 k_mutex_unlock(&spiLock);
 if(!ok){
  sectorCursorValid=false;
  return String("");
 }
 sectorCursor++;
 char h[1025];
 const char*hex="0123456789abcdef";
 for(int i=0;i<512;i++){
  h[2*i]=hex[sdScratch[i]>>4];
  h[2*i+1]=hex[sdScratch[i]&15];
 }
 h[1024]=0;
 return String(h);
}
#include "lte_uart.h"
static void bridgeWorker(void*,void*,void*){
 Bridge.begin(921600);
 Bridge.provide("logger.status",readState);
 Bridge.provide("logger.take",take);
 Bridge.provide("logger.command",submit);
 Bridge.provide("logger.sdread",sectorRead);
 Bridge.provide("logger.time",timeNow);
 Bridge.provide("logger.lter",lteRead);
 Bridge.provide("logger.ltex",lteWrite);
}

static void execute(const String&c){  // FW-3-7: no copies of c (strncmp and c[0] instead of startsWith/substring)
watchdogPaused=true;if(0){}
#ifdef LOGGER_BENCH_FORMAT
else if(c=="FORMAT16")format16GB();
#endif
else if(!strncmp(c.c_str(),"FILES",5)){
 if(sdLogging||sdWorking||recording)result="SD_BUSY_RECORDING";
 else sdFiles(strtoul(c.c_str()+5,nullptr,10));
}
else if(c=="SD"){
 if(sdLogging||sdWorking)result="SD_BUSY_RECORDING";
 else sdInit();
}
else if(c[0]=='R')sdRead(strtoul(c.c_str()+1,nullptr,10));
else if(c[0]=='W'){
 if(sdLogging||sdWorking)result="SD_BUSY_RECORDING";
 else {
  sdWrite(c);
  fatCached=0xffffffff;
  dirKnown=false;
 }
}
else if(c[0]=='H'){
 int colon=c.indexOf(':');
 unsigned offset=strtoul(c.c_str()+1,nullptr,10);  // stops at the colon
 int n=(c.length()-colon-1)/2;
 result=colon>0&&offset+n<=512&&decodeHex(c.c_str()+colon+1,c.length()-colon-1,sdScratch+offset,n)==n?"loaded":"rejected";
}
else if(c[0]=='C'){
 uint32_t bitrate=strtoul(c.c_str()+1,nullptr,10);
 if(bitrate==125000||bitrate==250000||bitrate==500000||bitrate==1000000){
  can1Init(bitrate);
  can2Init(bitrate);
  result="CAN1 listen-only / CAN2 sensor hub configured";
 }
 else result="invalid bitrate";
}
else if(c=="LOG1"||c=="LOG0"){
 recording=c=="LOG1";
 if(!recording){
  if(sdFailed)sdTail=sdHead;
  uint32_t until=millis()+20000;
  while((sdLogging||sdWorking||sdHead!=sdTail)&&millis()<until)delay(1);
 }
 result=recording?"recording":"stopped";
}
else result="unsupported";
completed++;
watchdogPaused=false;
}
