static void loggerBridgeSerialInit();
#define LOGGER_BRIDGE_SERIAL_INIT_HOOK loggerBridgeSerialInit
// FW-3-4 (2026-12-13): skip the library's Monitor and HCI (we never call their begin(); their constructors
// register nothing). Monitor alone kept its Stream vtable and four RpcDecoder::get_response instances: -2,928 B static.
#define BRIDGE_MONITOR_H
#define BRIDGE_HCI_H
#include <Arduino_RouterBridge.h>
#include <Arduino.h>
#include <vector>
#include <zephyr/drivers/spi.h>
#include <zephyr/drivers/i2c.h>
#include <stm32u585xx.h>
// 中身は役割ごとのファイルにある（FW-2-1、2026-12-13）。順番には意味がある：後のファイルは前のファイルの名前を使う
#include "bridge_uart.h"
#include "logger_shared.h"
#include "imu.h"
#include "gnss.h"
#include "can2.h"
#include "can1.h"
#include "gnss_profile.h"
#include "sd_card.h"
#include "obd_poll.h"
#include "watchdog.h"
#include "bridge_rpc.h"
// FW-3-5（案-FW-A5、2026-12-13）: like sdQueue (FW-1), the other big buffers come from the base firmware's
// malloc arena (about 424 KiB), not from the 128 KiB that holds the sketch. Their sizes stay written out where
// they are used (never sizeof: these are pointers now). Taken first in setup(), before anything uses them; with
// nothing allocated yet a failure means the board is broken, so setup() then stops with only the error LED on.
static bool allocateBuffers(){
 uint8_t*b=(uint8_t*)malloc(4*512+512+2048+128*sizeof(Can1Packet));
 if(!b)return false;
 fatBuf=b;sectorBuf=b+512;logBuf=b+1024;sdScratch=b+1536;
 lteTx=b+2048;lteRx=b+2560;
 can1Queue=(Can1Packet*)(b+4608);
 // FW-3-1: the thread stacks come from the kernel heap (CONFIG_HEAP_MEM_POOL_SIZE, 128 KiB), the way the
 // RouterBridge library already takes its 8 KiB update stack, instead of the 128 KiB that holds the sketch.
 bridgeStack=k_thread_stack_alloc(BRIDGE_STACK_BYTES,0);
 can1Stack=k_thread_stack_alloc(CAN1_STACK_BYTES,0);
 lteStack=k_thread_stack_alloc(LTE_STACK_BYTES,0);
 sdStack=k_thread_stack_alloc(SD_STACK_BYTES,0);
 return bridgeStack&&can1Stack&&lteStack&&sdStack;
}
void setup(){
 bool buffers=allocateBuffers();
 sdQueue=(uint8_t*)malloc(SD_QUEUE_BYTES);
 rows.b=(uint8_t*)malloc(rows.cap);
 canRows.b=(uint8_t*)malloc(canRows.cap);
 out(A3,LOW);
 out(A2,LOW);
 out(D4,HIGH);
 out(D10,HIGH);
 out(A4,HIGH);
 out(A0,HIGH);
 out(D3,HIGH);
 out(D2,LOW);
 out(D7,LOW);
 out(A1,HIGH);
 pinMode(D8,INPUT);
 out(D11,LOW);
 out(D13,LOW);
 pinMode(D12,INPUT);
 pinMode(A5,INPUT);
 pinMode(D6,INPUT);
 attachInterrupt(A5,imuISR,RISING);
 attachInterrupt(D6,ppsISR,RISING);
 leds(128);
 if(!buffers){
  leds(64);
  while(true)k_msleep(1000);
 }
 i2c_configure(bus,I2C_MODE_CONTROLLER|I2C_SPEED_SET(I2C_SPEED_FAST));
 for(int k=0;k<3;k++){
  profile(k);
  delay(200);
 }
 imuInit();
 sdInit();
 can1Init(500000);
 can2Init(500000);
 sdMounted=mountCard();
 // A first file that could not be made is tried once more by sdWorker, which then counts the error. Counted here (until 2026-12-26),
 // the worker made the file, stopped at the old error and the status stayed at "recording" with nothing written.
 if(sdMounted&&!sdQueue)sdFailure();
 else if(sdMounted)newSDLog();
 startSDWorker();
 k_thread_create(&can1Thread,can1Stack,CAN1_STACK_BYTES,can1Capture,nullptr,nullptr,nullptr,2,0,K_NO_WAIT);
 imuAt=imuLook=millis();
 loopHeartbeat=millis();
 k_timer_init(&watchdogTimer,loopWatchdog,nullptr);
 k_timer_start(&watchdogTimer,K_SECONDS(5),K_SECONDS(5));
 k_thread_create(&lteThread,lteStack,LTE_STACK_BYTES,lteWorker,nullptr,nullptr,nullptr,4,0,K_NO_WAIT);
 k_thread_create(&bridgeThread,bridgeStack,BRIDGE_STACK_BYTES,bridgeWorker,nullptr,nullptr,nullptr,5,0,K_NO_WAIT);
}
void loop(){loopHeartbeat=millis();String c;k_mutex_lock(&lock,K_FOREVER);c=queued;queued="";k_mutex_unlock(&lock);
#ifdef LOGGER_STALL_TEST
 // Bench-only build: stop the heartbeat without pausing the watchdog, or reset now.
 if(c=="STALLTEST")while(true)k_msleep(1000);
 if(c=="RESETNOW")NVIC_SystemReset();
#endif
  if(c.length())execute(c);
 uint32_t now=millis();
 if(now-imuLook>=1000){
  imuLook=now;
  uint8_t o=0;
  for(uint8_t v:raw)o|=v;
  if(!imuAddr||!o){
   imuResets+=imuAddr!=0;
   imuInit();
  }
 }
 if(now-imuAt>=10){
  imuAt+=10;
  if(now-imuAt>50)imuAt=now;
  imuPoll();
 }
 static uint32_t gp=0;
 if(now-gp>=10){
  gp=now;
  gnssPoll();
 }
 static uint32_t cfgAt=0;
 static uint8_t cfgStep=0;
 if((cfgStep||(int32_t)(now-gnssAt)>5000)&&now-cfgAt>=(cfgStep?200u:5000u)){
  cfgAt=now;
  profile(cfgStep);
  cfgStep=(cfgStep+1)%3;
 }
 can1Poll();
 obdPoll(now);
 can2Poll();
 static uint32_t st=0;
 if(now-st>=50){
  st=now;
  leds(128|(ltePower==3?2:0)|(hostAt&&now-hostAt<2000?4:0)|(gnssAt&&(int32_t)(now-gnssAt)<1000&&((navFix[0]>=3&&(navFix[1]&1))||((now/500)&1))?16:0)|(recording?32:0)|(imuErrors||gnssErrors||sdLogErrors||sdQueueDropped?64:0)|(canAt&&now-canAt<100?1:0));
  char h[4000];
  snprintf(h,sizeof(h),"{\"mcu_ms\":%lu,\"seq\":%lu,\"imu_address\":%u,\"imu_errors\":%lu,\"imu_irq\":%lu,\"imu_resets\":%lu,\"gnss_errors\":%lu,\"gnss_config\":%lu,\"dropped\":%lu,\"can1_ready\":%d,\"can2_mode\":%u,\"can_counts\":[%lu,%lu],\"can_overflow\":[%lu,%lu],\"sd_ready\":%d,\"sd_mounted\":%d,\"sd_logging\":%d,\"sd_file\":%lu,\"sd_bytes\":%lu,\"sd_errors\":%lu,\"sd_queue_dropped\":%lu,\"sd_blocks\":%lu,\"sd_alloc_ms\":%lu,\"sd_queue_max\":%lu,\"completed\":%lu,\"result\":\"",(unsigned long)millis(),(unsigned long)seq,imuAddr,(unsigned long)imuErrors,(unsigned long)irqRise,(unsigned long)imuResets,(unsigned long)gnssErrors,(unsigned long)gnssConfig,(unsigned long)dropped,can1Ready,can2Mode,(unsigned long)canCount[0],(unsigned long)canCount[1],(unsigned long)canOverflow[0],(unsigned long)canOverflow[1],sdReady,sdMounted,sdLogging,(unsigned long)logIndex,(unsigned long)logBytes,(unsigned long)sdLogErrors,(unsigned long)sdQueueDropped,(unsigned long)sdBlocks,(unsigned long)sdAllocMs,(unsigned long)sdQueueMax,(unsigned long)completed);
  // FW-3-6（案-FW-A6、2026-12-13）: result is escaped straight into h (\ " newline CR, as the four
  // String::replace calls did), leaving room for the closing quote; no copy of result on the heap.
  size_t n=strlen(h);
  if(n>sizeof(h)-3)n=sizeof(h)-3;
  for(const char*r=result.c_str();*r&&n<sizeof(h)-3;r++){
   char e=*r=='\\'?'\\':*r=='"'?'"':*r=='\n'?'n':*r=='\r'?'r':0;
   if(e){h[n++]='\\';h[n++]=e;}
   else h[n++]=*r;
  }
  h[n++]='"';
  h[n]=0;
  String s=h;
  char lt[160];
  snprintf(lt,sizeof(lt),",\"lte_power\":%lu,\"lte_overflows\":%lu,\"obd\":[%u,%lu,%lu,%lu]}",(unsigned long)ltePower,(unsigned long)lteOver,obdState,(unsigned long)obdSent,(unsigned long)obdRejected,(unsigned long)obdSnapshots);
  s+=lt;
  k_mutex_lock(&lock,K_FOREVER);
  state=s;
  k_mutex_unlock(&lock);
 }
 delay(1);
 }
