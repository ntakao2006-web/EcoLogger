// gnss_profile.h：受信機の設定（CFG-VALSET、SP-23・SP-7-8）（FW-2-1、2026-12-13に logger_impl.h から行を順番のまま移した。読み込む順は logger_impl.h のとおり）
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


