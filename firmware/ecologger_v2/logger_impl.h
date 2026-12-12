static void loggerBridgeSerialInit();
#define LOGGER_BRIDGE_SERIAL_INIT_HOOK loggerBridgeSerialInit
#include <Arduino_RouterBridge.h>
#include <Arduino.h>
#include <vector>
#include <zephyr/drivers/spi.h>
#include <zephyr/drivers/i2c.h>
#include <stm32u585xx.h>
// LPUART1 links Linux and MCU. FIFO absorbs interrupt latency; RTS/CTS prevents
// either side overrunning the other. Configure before the first RPC handshake.
static void loggerBridgeSerialInit(){
 unsigned key=irq_lock();uint32_t cr1=LPUART1->CR1;
 LPUART1->CR1=cr1&~USART_CR1_UE;
 LPUART1->CR3|=USART_CR3_RTSE|USART_CR3_CTSE;
 LPUART1->CR1=cr1|USART_CR1_FIFOEN;irq_unlock(key);
}
// Real acquisition. CAN1 starts listen-only and sends nothing but the OBD requests obd_query.h allows (SP-11,
// SPEC.md G-5). CAN2 is normal receive mode so it can ACK the dedicated sensor hub; it transmits nothing.
K_MUTEX_DEFINE(lock);
K_MUTEX_DEFINE(spiLock);
static const device *bus=DEVICE_DT_GET(DT_NODELABEL(i2c2));
static String queued="",state="{}",result="boot";
// For the next logger.take, as bytes (SP-21, 2026-12-07; was hex inside JSON, twice the size, and the
// 921600-baud link to Linux was ~97% busy). rows: IMU rows and NAV-PVT in arrival order, each
// [seq u32][ms u32][n u8][n bytes] (n 46 IMU, 0 failed IMU read, 92 NAV-PVT). canRows: each frame
// [ms u32][id u32][channel | ext<<2 | rtr<<3 u8][n u8][n bytes]. Little-endian. Fixed heap blocks from setup().
struct TakeQueue{uint8_t *b;unsigned n,cap;};
static TakeQueue rows{nullptr,0,3072},canRows{nullptr,0,6144};
static uint32_t hostAt=0,canAt=0;
static volatile uint32_t loopHeartbeat=0;
static volatile bool watchdogPaused=false;
static uint32_t completed=0,seq=0,imuErrors=0,imuResets=0,imuLook=0,gnssErrors=0,dropped=0,gnssAt=0,imuAt=0,canCount[2]={0,0},canOverflow[2]={0,0};
static uint8_t imuAddr=0,raw[46],navFix[2]={0},sdScratch[512];
static volatile bool recording=true;static volatile uint32_t irqRise=0;
static void out(int p,int v){digitalWrite(p,v);pinMode(p,OUTPUT);digitalWrite(p,v);}
static unsigned spiDelay=2;
static uint8_t sp(uint8_t v){
 uint8_t r=0;
 for(int i=7;i>=0;i--){
  GPIOB->BSRR=(v&(1<<i))?(1UL<<15):(1UL<<31);
  if(spiDelay)k_busy_wait(spiDelay);
  GPIOB->BSRR=1UL<<13;
  if(spiDelay)k_busy_wait(spiDelay);
  r=(r<<1)|((GPIOB->IDR>>14)&1);
  GPIOB->BSRR=1UL<<29;
 }
 return r;
}
static void hexByte(String &s,uint8_t v){const char *h="0123456789abcdef";s+=h[v>>4];s+=h[v&15];}
// One entry (head, then n bytes) appended for the next logger.take, if the queue stays within cap bytes.
// Caps hold about as long as the hex ones did and more: rows ~55 IMU rows (0.55 s), CAN ~340 8-byte frames.
static bool queueRow(TakeQueue &q,const uint8_t *head,int hn,const uint8_t *b,int n){
 k_mutex_lock(&lock,K_FOREVER);
 bool ok=q.b&&q.n+hn+n<=q.cap;
 if(ok){
  memcpy(q.b+q.n,head,hn);
  memcpy(q.b+q.n+hn,b,n);
  q.n+=hn+n;
 }
 k_mutex_unlock(&lock);
 return ok;
}
static void put32(uint8_t *p,uint32_t v){p[0]=v;p[1]=v>>8;p[2]=v>>16;p[3]=v>>24;}
static void leds(uint8_t v){
 if(k_mutex_lock(&spiLock,K_NO_WAIT))return;
 digitalWrite(D10,HIGH);
 digitalWrite(A4,HIGH);
 sp(v);
 digitalWrite(D7,HIGH);
 k_busy_wait(2);
 digitalWrite(D7,LOW);
 k_mutex_unlock(&spiLock);
}
static int nib(char c){return c>='0'&&c<='9'?c-'0':c>='a'&&c<='f'?c-'a'+10:-1;}
static int decode(String s,uint8_t *b,int max){
 if(s.length()%2||s.length()/2>(unsigned)max)return -1;
 for(unsigned i=0;i<s.length()/2;i++){
  int a=nib(s[2*i]),c=nib(s[2*i+1]);
  if(a<0||c<0)return -1;
  b[i]=(a<<4)|c;
 }
 return s.length()/2;
}
static String readState(){k_mutex_lock(&lock,K_FOREVER);String s=state;k_mutex_unlock(&lock);return s;}
// [1][rows length u16][rows][CAN frames] (EcoCapture-Web hardware.unpack_take); goes out as MessagePack bin.
static std::vector<uint8_t> take(){
 hostAt=millis();
 k_mutex_lock(&lock,K_FOREVER);
 unsigned n=rows.n;
 std::vector<uint8_t> s(3+n+canRows.n);
 uint8_t *p=s.data();
 p[0]=1;
 p[1]=n;
 p[2]=n>>8;
 if(n)memcpy(p+3,rows.b,n);
 if(canRows.n)memcpy(p+3+n,canRows.b,canRows.n);
 rows.n=canRows.n=0;
 k_mutex_unlock(&lock);
 return s;
}
static int submit(String c){
 k_mutex_lock(&lock,K_FOREVER);
 if(queued.length()){
  k_mutex_unlock(&lock);
  return -1;
 }
 queued=c;
 k_mutex_unlock(&lock);
 return 0;
}
static int iw(uint8_t r,uint8_t v){int rc=i2c_reg_write_byte(bus,imuAddr,r,v);if(rc)imuErrors++;return rc;}
static void imuISR(){irqRise++;}
// Looked for once in setup() and, while not found, again every second from loop() (SP-22, 2026-12-07): the BNO055
// is not reset with the STM32, so a reset in the middle of a read can leave it holding the bus for a moment, and
// the one look in setup() then missed it (imu_address 0, no G until the next reset). Once found: ~70 ms of setup.
// SP-35 (2026-12-10): a BNO055 that reset itself on the road went back to CONFIG mode while it still answered: every data register 0,
// not set up again, 27 minutes without G (70,386 rows all 0; none in 611,494 rows of a normal drive: NDOF always has gravity and a
// temperature), and its interrupt line left high made every imuPoll() add the clearing read and write (the loop ran at ~81 Hz).
// So loop() looks at the last read once a second and, if all 0, sets it up again (imu_resets). Reading the operating mode (0x3D) instead
// cost more of the static budget (130,365 B is the most known to start); the unused read of the interrupt status (0x37) went for room.
// SP-36 (2026-12-11): the first look ran at once (imuLook from 0, and the sketch starts with millis() already past 1 s) and found the
// buffer all 0 before any read, so every start counted one reset. setup() now starts the count, so the first look follows real reads.
// SP-38 (2026-12-11, trial): the BNO055 any-motion interrupt (page 1: INT_EN 0x10, INT_MSK 0x0F, AM threshold/settings 0x11-0x12) is
// no longer set up, and imuPoll() no longer writes SYS_TRIGGER (0x3F = 0xC0) whenever A5 is high (about 9 times a second on the road;
// only imu_irq counted it). INT_EN is written 0 because the BNO055 keeps it over an MCU reset, and the 0x3F write in CONFIG mode now
// also clears a latched interrupt. imu_irq stays in the status and should now stay 0. To see if the writes caused the resets on the road.
static void imuInit(){
 uint8_t id=0;
 for(int a=0x28;a<=0x29;a++)if(!i2c_reg_read_byte(bus,a,0,&id)&&id==0xa0){
  imuAddr=a;
  break;
 }
 if(!imuAddr)return;
 iw(7,0);
 iw(0x3d,0);
 delay(25);
 iw(0x3e,0);
 iw(0x3b,0);
 iw(0x3f,0xc0);
 delay(20);
 iw(7,1);
 iw(0x10,0);
 iw(7,0);
 iw(0x3d,12);
 delay(25);
}
static void sdRecord(uint8_t,uint32_t,const uint8_t*,int);
#include "ubx_parse.h"
static void imuPoll(){
 bool valid=imuAddr&&!i2c_burst_read(bus,imuAddr,8,raw,46);
 if(imuAddr&&!valid)imuErrors++;
 seq++;
 if(valid){
  sdRecord(1,millis(),raw,46);
 }
 else sdRecord(4,millis(),nullptr,0);
 uint8_t h[9];
 put32(h,seq);
 put32(h+4,millis());
 h[8]=valid?46:0;
 if(!queueRow(rows,h,9,raw,h[8])&&recording)dropped++;
}
// GNSS over I2C (DDC). NAV-PVT goes to SD and Linux; NAV-SAT (summarised) and the NAV-SLAS header go to SD only,
// once a second (SP-7-8: which augmentation, SBAS or QZSS SLAS, the solution used). At most 256 bytes per call
// (about 6 ms of I2C): NAV-SAT is about 0.7 KB and is read over a few calls, so the loop never waits ~18 ms for it.
// Any other good frame (ACK/NAK of the settings, the UBX-MON-COMMS asked for in profile(0)) goes to SD type 10:
// class, id, length (2), then up to 94 bytes of it (SP-7-8, 2026-12-11: no NAV-SAT or NAV-SLAS ever reached the card).
static UbxParser ubx;
static void fatClock(const uint8_t*p);  // sd_logger.h (SP-25)
// SP-17: the receiver's time pulse (MAX-M10M TIMEPULSE, rising at the top of each second) comes in on D6. The ISR
// stamps the MCU clock; the next fully resolved NAV-PVT whose iTOW is a whole second names that edge (GPS and UTC
// seconds start together: they differ by whole leap seconds). The MCU only keeps the pair and the period between
// edges (MCU microseconds per second, about 997,300: the MCU clock runs ~0.27% slow); Linux turns iTOW into UTC with
// the NAV-PVTs it already decodes (EcoCapture-Web/gnss_clock.py). SD type 9 keeps each pair for the PC: iTOW,
// micros() at the edge, period, stamped with the NAV-PVT's own time so the card stays in time order (sd_decode.py).
static volatile uint32_t ppsEdgeUs=0,ppsEdgeMs=0,ppsEdges=0;
static uint32_t ppsItow=0,ppsUs=0,ppsMs=0,ppsPeriod=0,ppsSeen=0;
static void ppsISR(){ppsEdgeUs=micros();ppsEdgeMs=millis();ppsEdges++;}
static void ppsPair(const uint8_t *p){
 uint32_t itow;memcpy(&itow,p,4);
 if((p[11]&7)!=7||itow%1000)return;  // validDate, validTime, fullyResolved; the epoch at the top of a second
 unsigned key=irq_lock();uint32_t eu=ppsEdgeUs,em=ppsEdgeMs,n=ppsEdges;irq_unlock(key);
 if(n==ppsSeen||micros()-eu>900000)return;  // no new edge in the last 0.9 s
 ppsSeen=n;uint32_t k=(itow-ppsItow)/1000,per=k&&k<=10?(eu-ppsUs)/k:0;
 key=irq_lock();ppsItow=itow;ppsUs=eu;ppsMs=em;if(per>=985000&&per<=1015000)ppsPeriod=per;irq_unlock(key);
 uint32_t r[3]={itow,eu,ppsPeriod};sdRecord(9,gnssAt,(const uint8_t*)r,12);
}
// "[micros(),millis(),iTOW of the last paired edge (ms),micros() at it,millis() at it,period (us),edges seen]",
// read at the moment of the call. Nothing paired yet: millis() at it is 0.
static String timeNow(){
  unsigned key=irq_lock();
 uint32_t v[7]={(uint32_t)micros(),millis(),ppsItow,ppsUs,ppsMs,ppsPeriod,ppsEdges};
 irq_unlock(key);
  char t[96];
 snprintf(t,sizeof(t),"[%lu,%lu,%lu,%lu,%lu,%lu,%lu]",(unsigned long)v[0],(unsigned long)v[1],(unsigned long)v[2],(unsigned long)v[3],(unsigned long)v[4],(unsigned long)v[5],(unsigned long)v[6]);
 return String(t);
}
static void gnssPoll(){
 uint8_t n[2];
 if(i2c_burst_read(bus,0x42,0xfd,n,2)){
  gnssErrors++;
  return;
 }
 int count=min(256,((int)n[0]<<8)|n[1]);
 while(count>0){
  uint8_t b[64];
  int take=min(64,count);
  if(i2c_burst_read(bus,0x42,0xff,b,take)){
   gnssErrors++;
   break;
  }
  count-=take;
  for(int j=0;j<take;j++){
   if(!ubx.feed(b[j]))continue;
   uint8_t *f=ubx.f;
   bool nv=f[2]==1;
   if(nv&&f[3]==7&&ubx.len==100){
    uint8_t *nav=f+6;
    navFix[0]=nav[20];
    navFix[1]=nav[21];
    gnssAt=millis();
    fatClock(nav);
    ppsPair(nav);
    sdRecord(2,gnssAt,nav,92);
    uint8_t h[9];
    put32(h,seq);
    put32(h+4,gnssAt);
    h[8]=92;
    queueRow(rows,h,9,nav,92);
   }
   else if(nv&&f[3]==0x35&&ubx.len>=16){
    uint8_t s[9];
    memcpy(s,f+6,4);
    s[4]=f[11];
    memcpy(s+5,ubx.sat,4);
    sdRecord(5,millis(),s,9);
   }
   else if(nv&&f[3]==0x42&&ubx.len>=28)sdRecord(6,millis(),f+6,20);
   else sdRecord(10,millis(),f+2,(ubx.len<100?ubx.len:100)-2);
  }
 }
}
static uint8_t rr(uint8_t a){
 k_mutex_lock(&spiLock,K_FOREVER);
 digitalWrite(D10,LOW);
 sp(3);
 sp(a);
 uint8_t v=sp(255);
 digitalWrite(D10,HIGH);
 k_mutex_unlock(&spiLock);
 return v;
}
static void wr(uint8_t a,uint8_t v){
 k_mutex_lock(&spiLock,K_FOREVER);
 digitalWrite(D10,LOW);
 sp(2);
 sp(a);
 sp(v);
 digitalWrite(D10,HIGH);
 k_mutex_unlock(&spiLock);
}
static void bm(uint8_t a,uint8_t m,uint8_t v){
 k_mutex_lock(&spiLock,K_FOREVER);
 digitalWrite(D10,LOW);
 sp(5);
 sp(a);
 sp(m);
 sp(v);
 digitalWrite(D10,HIGH);
 k_mutex_unlock(&spiLock);
}
static void frame(int channel,uint32_t id,bool ext,bool rtr,uint8_t *b,int n,uint32_t captured=0){
 if(!captured)captured=millis();
 uint8_t h[10];
 put32(h,captured);
 put32(h+4,id);
 h[8]=channel|ext<<2|rtr<<3;
 h[9]=n;
 canCount[channel-1]++;
 canAt=captured;
 uint8_t rec[15];
 rec[0]=channel;
 memcpy(rec+1,&id,4);
 rec[5]=ext|(rtr<<1);
 rec[6]=n;
 memcpy(rec+7,b,n);
 sdRecord(3,canAt,rec,7+n);
 if(!queueRow(canRows,h,10,b,n))__atomic_fetch_add(&canOverflow[channel-1],1,__ATOMIC_RELAXED);
}
static uint8_t can2Mode=4;
// MCP25625 Y1 is 20 MHz: 20 TQ at 125/250/500 kbps, 10 TQ at 1 Mbps (80% sample point).
static void can2Init(uint32_t bitrate){
 k_mutex_lock(&spiLock,K_FOREVER);
 digitalWrite(D10,LOW);
 sp(0xc0);
 digitalWrite(D10,HIGH);
 delay(10);
 wr(0x2a,bitrate==1000000?0:10000000UL/(bitrate*20)-1);
 wr(0x29,bitrate==1000000?0x9a:0xbe);
 wr(0x28,bitrate==1000000?1:3);
 wr(0x60,0x64);
 wr(0x70,0x60);
 wr(0x0f,0x00);
 delay(10);
 can2Mode=rr(0x0e)>>5;
 k_mutex_unlock(&spiLock);
}
static void can2Poll(){
 if(k_mutex_lock(&spiLock,K_NO_WAIT))return;
 uint8_t flags=rr(0x2c);
 for(int buf=0;buf<2;buf++)if(flags&(1<<buf)){
  uint8_t b[13];
  digitalWrite(D10,LOW);
  sp(buf?0x94:0x90);
  for(int i=0;i<13;i++)b[i]=sp(255);
  digitalWrite(D10,HIGH);
  bm(0x2c,1<<buf,0);
  bool ext=b[1]&8;
  uint32_t id=((uint32_t)b[0]<<3)|(b[1]>>5);
  if(ext)id=(id<<18)|((uint32_t)(b[1]&3)<<16)|((uint32_t)b[2]<<8)|b[3];
  frame(2,id,ext,b[4]&0x40,b+5,min(8,b[4]&15));
 }
 if(rr(0x2d)&0xc0){
  canOverflow[1]++;
  bm(0x2d,0xc0,0);
 }
 can2Mode=rr(0x0e)>>5;
 k_mutex_unlock(&spiLock);
}
static volatile bool can1Ready=false;
// The high-priority capture worker never allocates, takes SPI locks, or writes SD.
// A single producer/consumer queue decouples the three-entry hardware FIFO from
// JSON generation and filesystem latency. Timestamps are taken at capture.
// 17 bytes, packed (SP-11 needed the RAM): id holds the extended flag in bit 31 and the remote flag in bit 30.
struct __attribute__((packed)) Can1Packet { uint32_t ms,id; uint8_t n,data[8]; };
static Can1Packet can1Queue[128];
static uint32_t can1Head=0,can1Tail=0;
K_THREAD_STACK_DEFINE(can1Stack,1536);
static struct k_thread can1Thread;
static void can1Capture(void*,void*,void*) {
 while(true) {
  if(can1Ready) {
   for(unsigned count=0;count<3&&(FDCAN1->RXF0S&15);++count) {
    unsigned idx=(FDCAN1->RXF0S>>8)&3;
    volatile uint32_t *m=(volatile uint32_t *)(SRAMCAN_BASE+176+idx*72);
    uint32_t h=m[0],d=m[1],at=millis();uint8_t data[8];
    for(int i=0;i<8;i++)data[i]=m[2+i/4]>>(8*(i%4));
    FDCAN1->RXF0A=idx;
    uint32_t head=__atomic_load_n(&can1Head,__ATOMIC_RELAXED),tail=__atomic_load_n(&can1Tail,__ATOMIC_ACQUIRE);
    if(head-tail<128) {
          Can1Packet &p=can1Queue[head&127];
     p.ms=at;
     p.id=((h&(1UL<<30))?(h&0x1fffffff)|(1UL<<31):(h>>18)&0x7ff)|(h&(1UL<<29))<<1;
     p.n=min(8,(int)((d>>16)&15));memcpy(p.data,data,8);
     __atomic_store_n(&can1Head,head+1,__ATOMIC_RELEASE);
    } else __atomic_fetch_add(&canOverflow[0],1,__ATOMIC_RELAXED);
   }
   if(FDCAN1->IR&FDCAN_IR_RF0L){__atomic_fetch_add(&canOverflow[0],1,__ATOMIC_RELAXED);FDCAN1->IR=FDCAN_IR_RF0L;}
  }
  k_usleep(100);
 }
}
// SP-11: obdState 0 listen-only, 1 may send OBD requests, 2 stopped after transmit errors (until reboot).
// can1Init(rate,false) leaves listen-only for normal mode: CAN1 then ACKs the car's frames, and a request that is
// not ACKed is not retried (DAR), so nothing keeps sending to a sleeping ECU. Setting CCE empties the RX FIFO,
// so a frame or two can be missed at that moment (once per boot, and on the way back after errors).
static uint8_t obdState=0;static uint32_t can1Rate=500000;
static void can1Init(uint32_t bitrate,bool listen=true){
 obdState&=2;
 can1Rate=bitrate;
 can1Ready=false;
 RCC->APB1ENR2|=RCC_APB1ENR2_FDCAN1EN;
 RCC->CCIPR1&=~RCC_CCIPR1_FDCANSEL;
 GPIOA->MODER=(GPIOA->MODER&~((3UL<<22)|(3UL<<24)))|(2UL<<22)|(2UL<<24);
 GPIOA->AFR[1]=(GPIOA->AFR[1]&~((15UL<<12)|(15UL<<16)))|(9UL<<12)|(9UL<<16);
 FDCAN1->CCCR&=~FDCAN_CCCR_CSR;
 uint32_t wake=millis()+50;
 while((FDCAN1->CCCR&FDCAN_CCCR_CSA)&&millis()<wake){
 }
 FDCAN1->CCCR|=FDCAN_CCCR_INIT;
 uint32_t end=millis()+50;
 while(!(FDCAN1->CCCR&1)&&millis()<end){
 }
 if(!(FDCAN1->CCCR&1))return;
 FDCAN1->CCCR|=FDCAN_CCCR_CCE;
 FDCAN_CONFIG->CKDIV=0;
 FDCAN1->NBTP=((16000000UL/(bitrate*16)-1)<<16)|(12UL<<8)|1;
 FDCAN1->RXGFC=0;
 uint32_t c=FDCAN1->CCCR&~(FDCAN_CCCR_FDOE|FDCAN_CCCR_BRSE|FDCAN_CCCR_MON);
 FDCAN1->CCCR=listen?c|FDCAN_CCCR_MON:c|FDCAN_CCCR_DAR;
 FDCAN1->CCCR&=~FDCAN_CCCR_INIT;
 can1Ready=true;
}
// Standard id, 8 bytes, into the TX FIFO (message RAM offset 632, three 72-byte elements). Only obdSend calls it.
static bool obdHwSend(uint32_t id,const uint8_t*d){
 uint32_t q=FDCAN1->TXFQS;
 if(obdState!=1||(FDCAN1->CCCR&(FDCAN_CCCR_MON|FDCAN_CCCR_INIT))||(q&(1UL<<21)))return false;
 unsigned i=(q>>16)&3;
 volatile uint32_t*m=(volatile uint32_t*)(SRAMCAN_BASE+632+i*72);
 m[0]=(id&0x7ff)<<18;
 m[1]=8UL<<16;
 m[2]=d[0]|d[1]<<8|d[2]<<16|(uint32_t)d[3]<<24;
 m[3]=d[4]|d[5]<<8|d[6]<<16|(uint32_t)d[7]<<24;
 FDCAN1->TXBAR=1UL<<i;
 return true;
}
#include "obd_query.h"
static Obd obd;
static void can1Poll(){
 for(unsigned budget=0;budget<128;++budget){
  uint32_t tail=__atomic_load_n(&can1Tail,__ATOMIC_RELAXED),head=__atomic_load_n(&can1Head,__ATOMIC_ACQUIRE);
  if(tail==head)break;
  Can1Packet p=can1Queue[tail&127];
  __atomic_store_n(&can1Tail,tail+1,__ATOMIC_RELEASE);
  frame(1,p.id&0x1fffffff,p.id>>31,(p.id>>30)&1,p.data,p.n,p.ms);
  if(p.id==0x7e8)obd.rx(p.data,p.n,p.ms);
 }
}
static void ubxConfig(uint8_t *p,int n){
 uint8_t f[160]={0xb5,0x62,6,0x8a,(uint8_t)n,0};
 memcpy(f+6,p,n);
 uint8_t a=0,b=0;
 for(int i=2;i<n+6;i++){
  a+=f[i];
  b+=a;
 }
 f[n+6]=a;
 f[n+7]=b;
 i2c_write(bus,f,n+8,0x42);
}
// SP-23: the receiver's settings (RAM only) as 3 CFG-VALSETs 200 ms apart: setup() sends them all, loop() again one at a time
// while no NAV-PVT has come for 5 s (the receiver starts without NAV-PVT, so a boot whose settings were lost had no position at all, 12/7)
// gnssAt is set in gnssPoll() after loop() took now, so it can be newer than now: compare signed (12/9 on the board, unsigned it
// wrapped and the settings went out again every 5 s while positions came)
static uint32_t gnssConfig=0;
static void profile(int k){gnssConfig+=k==0;
 // k==0 also asks for UBX-MON-COMMS on I2C every 50th event (SP-7-8, 2026-12-11; CFG-MSGOUT-UBX_MON_COMMS_I2C 0x2091034f):
 // here and not in k==2, so that a refusal of this key could not cost NAV-PVT. It ends up as SD type 10 (gnssPoll()).
 // k==0 also stops NMEA on UART1 (CFG-UART1OUTPROT-NMEA 0x10740002 = 0; nothing reads D0/D1 since the move to I2C): left at
 // its default it cannot keep up at 10 Hz, and the receiver's shared TX memory ran out (MON-COMMS on the board 12/12: UART1 99% full,
 // tx_alloc_error), so the long NAV-SAT never came out (SD type 5 was 0 from 12/2).
  if(k==0){
  uint8_t safe[]={0,1,0,0,1,0,0x21,0x30,0xe8,3,0x4f,3,0x91,0x20,50,2,0,0x74,0x10,0};
  ubxConfig(safe,sizeof(safe));
  return;
 }
  uint32_t keys[]={0x1031001f,0x10310001,0x10310021,0x10310007,0x10310022,0x1031000d,0x1031000f,0x10310025,0x10310018,0x10310024,0x10310012,0x10310020,0x10310005};
  if(k==1){
  uint8_t p[80]={0,1,0,0};
  for(int i=0;i<13;i++){
   memcpy(p+4+5*i,keys+i,4);
   p[8+5*i]=i==5?0:1;
  }
  ubxConfig(p,69);
  return;
 }
  uint8_t rate[]={0,1,0,0,1,0,0x72,0x10,1,2,0,0x72,0x10,0,6,0,0x91,0x20,1,0x15,0,0x91,0x20,10,0x36,3,0x91,0x20,10,1,0,0x21,0x30,100,0,2,0,0x21,0x30,1,0,0x21,0,0x11,0x20,4};
 ubxConfig(rate,sizeof(rate));
}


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
// SP-11: once a second, the bus is alive if 50 or more CAN1 frames came in (so the bit rate is right). Then
// leave listen-only and snapshot; snapshot again when the bus comes back or a new SD file starts. TEC 16 or
// more, error passive or bus-off: back to listen-only until reboot.
static uint32_t obdCount=0,obdSecond=0;static bool obdAlive=false;
static void obdPoll(uint32_t now){
 if(obdState==1&&((FDCAN1->ECR&255)>=16||(FDCAN1->PSR&(FDCAN_PSR_EP|FDCAN_PSR_BO)))){can1Init(can1Rate);obdState=2;}
 if(now-obdSecond>=1000){obdSecond=now;bool was=obdAlive;obdAlive=canCount[0]-obdCount>=50;obdCount=canCount[0];
  if(obdAlive&&!obdState&&can1Ready){can1Init(can1Rate,false);obdState=can1Ready;}
  if(obdAlive&&obdState==1&&(!was||(obd.cur==0xffff&&sdLogging&&obd.file!=logIndex)))obd.start(now,logIndex,was?1:2);}
 obd.tick(now,obdAlive&&obdState==1);
}
// Restart the MCU if the acquisition loop stops for 30 s. A kernel timer instead
// of a thread: no extra stack in the 128 KiB sketch RAM. sys_reboot is not
// exported to UNO Q sketches (LLEXT), so reset through SCB->AIRCR.
static struct k_timer watchdogTimer;
static void loopWatchdog(struct k_timer*){
 uint32_t now=millis(),seen=loopHeartbeat;
 if(seen&&!watchdogPaused&&now-seen>30000)NVIC_SystemReset();
}
K_THREAD_STACK_DEFINE(bridgeStack,4096);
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

static void execute(String c){watchdogPaused=true;if(0){}
#ifdef LOGGER_BENCH_FORMAT
else if(c=="FORMAT16")format16GB();
#endif
else if(c.startsWith("FILES")){
 if(sdLogging||sdWorking||recording)result="SD_BUSY_RECORDING";
 else sdFiles(strtoul(c.c_str()+5,nullptr,10));
}
else if(c=="SD"){
 if(sdLogging||sdWorking)result="SD_BUSY_RECORDING";
 else sdInit();
}
else if(c.startsWith("R"))sdRead(strtoul(c.c_str()+1,nullptr,10));
else if(c.startsWith("W")){
 if(sdLogging||sdWorking)result="SD_BUSY_RECORDING";
 else {
  sdWrite(c);
  fatCached=0xffffffff;
  dirKnown=false;
 }
}
else if(c.startsWith("H")){
 int colon=c.indexOf(':');
 unsigned offset=strtoul(c.substring(1,colon).c_str(),nullptr,10);
 int n=(c.length()-colon-1)/2;
 result=colon>0&&offset+n<=512&&decode(c.substring(colon+1),sdScratch+offset,n)==n?"loaded":"rejected";
}
else if(c.startsWith("C")){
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
void setup(){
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
 if(sdMounted&&(!sdQueue||!newSDLog()))sdFailure();
 startSDWorker();
 k_thread_create(&can1Thread,can1Stack,K_THREAD_STACK_SIZEOF(can1Stack),can1Capture,nullptr,nullptr,nullptr,2,0,K_NO_WAIT);
 imuAt=imuLook=millis();
 loopHeartbeat=millis();
 k_timer_init(&watchdogTimer,loopWatchdog,nullptr);
 k_timer_start(&watchdogTimer,K_SECONDS(5),K_SECONDS(5));
 k_thread_create(&lteThread,lteStack,K_THREAD_STACK_SIZEOF(lteStack),lteWorker,nullptr,nullptr,nullptr,4,0,K_NO_WAIT);
 k_thread_create(&bridgeThread,bridgeStack,K_THREAD_STACK_SIZEOF(bridgeStack),bridgeWorker,nullptr,nullptr,nullptr,5,0,K_NO_WAIT);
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
  String escaped=result;
  escaped.replace("\\","\\\\");
  escaped.replace("\"","\\\"");
  escaped.replace("\n","\\n");
  escaped.replace("\r","\\r");
  char h[4000];
  snprintf(h,sizeof(h),"{\"mcu_ms\":%lu,\"seq\":%lu,\"imu_address\":%u,\"imu_errors\":%lu,\"imu_irq\":%lu,\"imu_resets\":%lu,\"gnss_errors\":%lu,\"gnss_config\":%lu,\"dropped\":%lu,\"can1_ready\":%d,\"can2_mode\":%u,\"can_counts\":[%lu,%lu],\"can_overflow\":[%lu,%lu],\"sd_ready\":%d,\"sd_mounted\":%d,\"sd_logging\":%d,\"sd_file\":%lu,\"sd_bytes\":%lu,\"sd_errors\":%lu,\"sd_queue_dropped\":%lu,\"sd_blocks\":%lu,\"sd_alloc_ms\":%lu,\"sd_queue_max\":%lu,\"completed\":%lu,\"result\":\"%s\"",(unsigned long)millis(),(unsigned long)seq,imuAddr,(unsigned long)imuErrors,(unsigned long)irqRise,(unsigned long)imuResets,(unsigned long)gnssErrors,(unsigned long)gnssConfig,(unsigned long)dropped,can1Ready,can2Mode,(unsigned long)canCount[0],(unsigned long)canCount[1],(unsigned long)canOverflow[0],(unsigned long)canOverflow[1],sdReady,sdMounted,sdLogging,(unsigned long)logIndex,(unsigned long)logBytes,(unsigned long)sdLogErrors,(unsigned long)sdQueueDropped,(unsigned long)sdBlocks,(unsigned long)sdAllocMs,(unsigned long)sdQueueMax,(unsigned long)completed,escaped.c_str());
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
