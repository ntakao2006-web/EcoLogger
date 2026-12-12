// obd_poll.h：OBDの問い合わせを始める・止める判断（SP-11）（FW-2-1、2026-12-13に logger_impl.h から行を順番のまま移した。読み込む順は logger_impl.h のとおり）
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
