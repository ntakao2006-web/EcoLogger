// imu.h：IMU（BNO055、I2C2）：探す・設定する・読む（SP-22・SP-35・SP-36・SP-38）（FW-2-1、2026-12-13に logger_impl.h から行を順番のまま移した。読み込む順は logger_impl.h のとおり）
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
