// logger_shared.h：共通のもの：ロック・状態の文字列・logger.takeの待ち行列・数え・ピンとSPIの手回し・LED・16進の読み・take/submit（FW-2-1、2026-12-13に logger_impl.h から行を順番のまま移した。読み込む順は logger_impl.h のとおり）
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
static uint8_t imuAddr=0,raw[46],navFix[2]={0},*sdScratch=nullptr;  // sdScratch: 512 B from allocateBuffers() (FW-3, 案-FW-A5)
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
// FW-3-7 (案-FW-A7, 2026-12-13): reads the hex in place (the H command passed a substring copy before).
static int decodeHex(const char*s,unsigned len,uint8_t *b,int max){
 if(len%2||len/2>(unsigned)max)return -1;
 for(unsigned i=0;i<len/2;i++){
  int a=nib(s[2*i]),c=nib(s[2*i+1]);
  if(a<0||c<0)return -1;
  b[i]=(a<<4)|c;
 }
 return len/2;
}
static int decode(const String&s,uint8_t *b,int max){return decodeHex(s.c_str(),s.length(),b,max);}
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
