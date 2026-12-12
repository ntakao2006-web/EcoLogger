// gnss.h：GNSS（MAX-M10M、I2C）：電文の読み取り・1秒パルス（SP-17）・logger.time（FW-2-1、2026-12-13に logger_impl.h から行を順番のまま移した。読み込む順は logger_impl.h のとおり）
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
