// watchdog.h：ループの見張り（30秒止まったらMCUを起こし直す）（FW-2-1、2026-12-13に logger_impl.h から行を順番のまま移した。読み込む順は logger_impl.h のとおり）
// Restart the MCU if the acquisition loop stops for 30 s. A kernel timer instead
// of a thread: no extra stack in the 128 KiB sketch RAM. sys_reboot is not
// exported to UNO Q sketches (LLEXT), so reset through SCB->AIRCR.
static struct k_timer watchdogTimer;
static void loopWatchdog(struct k_timer*){
 uint32_t now=millis(),seen=loopHeartbeat;
 if(seen&&!watchdogPaused&&now-seen>30000)NVIC_SystemReset();
}
