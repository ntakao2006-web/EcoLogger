// can2.h：CAN2（MCP25625、SPI）：レジスターの読み書き・センサーハブの受信。frame()はCAN1も使う（FW-2-1、2026-12-13に logger_impl.h から行を順番のまま移した。読み込む順は logger_impl.h のとおり）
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
