// can1.h：CAN1（FDCAN1）：受け取りのスレッド・初期化・OBDの送り口（SP-11）（FW-2-1、2026-12-13に logger_impl.h から行を順番のまま移した。読み込む順は logger_impl.h のとおり）
static volatile bool can1Ready=false;
// The high-priority capture worker never allocates, takes SPI locks, or writes SD.
// A single producer/consumer queue decouples the three-entry hardware FIFO from
// JSON generation and filesystem latency. Timestamps are taken at capture.
// 17 bytes, packed (SP-11 needed the RAM): id holds the extended flag in bit 31 and the remote flag in bit 30.
struct __attribute__((packed)) Can1Packet { uint32_t ms,id; uint8_t n,data[8]; };
static Can1Packet*can1Queue=nullptr;  // 128 packets from allocateBuffers() (FW-3, 案-FW-A5)
static uint32_t can1Head=0,can1Tail=0;
static constexpr size_t CAN1_STACK_BYTES=1536;
static k_thread_stack_t*can1Stack=nullptr;  // from the kernel heap in allocateBuffers() (FW-3-1)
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
