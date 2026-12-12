// sd_card.h：SDカード：SPIのコマンド・初期化・Linuxからの書き込み。続けて記録（sd_logger.h）とLinuxからの読み出し（FW-2-1、2026-12-13に logger_impl.h から行を順番のまま移した。読み込む順は logger_impl.h のとおり）
static int sdCmd(uint8_t cmd,uint32_t arg,uint8_t crc){
 k_mutex_lock(&spiLock,K_FOREVER);
 digitalWrite(A4,HIGH);
 sp(255);
 digitalWrite(A4,LOW);
 sp(0x40|cmd);
 for(int i=3;i>=0;i--)sp((arg>>(8*i))&255);
 sp(crc);
 for(int i=0;i<32;i++){
  uint8_t r=sp(255);
  if(!(r&128))return r;
 }
 return 255;
}
static void sdDone(){digitalWrite(A4,HIGH);sp(255);k_mutex_unlock(&spiLock);}
static bool sdReadData(uint8_t *b,int n){
 uint32_t end=millis()+1500;
 uint8_t token;
 do{
  token=sp(255);
  if(token!=255)break;
 }
 while(millis()<end);
 if(token!=0xfe)return false;
 for(int i=0;i<n;i++)b[i]=sp(255);
 sp(255);
 sp(255);
 return true;
}
bool sdReady=false,sdHighCapacity=false;
static void sdInit(){
 k_mutex_lock(&spiLock,K_FOREVER);
 spiDelay=2;
 digitalWrite(D10,HIGH);
 digitalWrite(A4,HIGH);
 for(int i=0;i<12;i++)sp(255);
 int r0=sdCmd(0,0,0x95);
 sdDone();
 int r8=sdCmd(8,0x1aa,0x87);
 uint8_t r7[4];
 for(int i=0;i<4;i++)r7[i]=sp(255);
 sdDone();
 int r=255;
 uint32_t end=millis()+3000;
 if(r0==1)do{
  sdCmd(55,0,1);
  sdDone();
  r=sdCmd(41,0x40000000,1);
  sdDone();
  if(r==0)break;
  delay(10);
 }
 while(millis()<end);
 sdReady=r==0;
 int ro=sdCmd(58,0,1);
 uint8_t ocr[4];
 for(int i=0;i<4;i++)ocr[i]=sp(255);
 sdDone();
 sdHighCapacity=ocr[0]&0x40;
 spiDelay=0;
 result=sdReady?"SD ready":"SD not detected";
 k_mutex_unlock(&spiLock);
}
static void sdWrite(String c){
 uint32_t sector=strtoul(c.substring(1).c_str(),nullptr,10);
 if(!sdReady){
  result="SD_WRITE_REJECTED";
  return;
 }
 int r=sdCmd(24,sdHighCapacity?sector:sector*512,1);
 if(r){
  result="SD_WRITE_CMD_ERROR";
  sdDone();
  return;
 }
 sp(255);
 sp(0xfe);
 for(int i=0;i<512;i++)sp(sdScratch[i]);
 sp(255);
 sp(255);
 uint8_t token=sp(255);
 uint32_t end=millis()+3000;
 uint8_t busy;
 do{
  busy=sp(255);
  if(busy==255)break;
 }
 while(millis()<end);
 char t[90];
 snprintf(t,sizeof(t),"write_token=0x%02x accepted=%d busy_done=%d",token,(token&0x1f)==5,busy==255);
 result=t;
 sdDone();
}


#include "sd_logger.h"
// FORMAT16 (bench card only) is left out of the normal image to keep static RAM under the boot limit (SP-7-8).
#ifdef LOGGER_BENCH_FORMAT
#include "sd_format.h"
#endif
static uint32_t sectorCursor; static bool sectorCursorValid=false;
static bool sectorBounds(uint32_t lba){
 return sdReady&&!recording&&!sdLogging&&!sdWorking&&(!lba||(sdMounted&&lba>=partStart&&lba-partStart<partSize));
}
static void sdRead(uint32_t lba){
 sectorCursorValid=sectorBounds(lba);
 sectorCursor=lba;
 result=sectorCursorValid?"sector ready":"SD_READ_REJECTED";
}
