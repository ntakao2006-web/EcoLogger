// bridge_uart.h：LPUART1（LinuxとMCUの間）の設定。最初のRPCより前に呼ぶ（FW-2-1、2026-12-13に logger_impl.h から行を順番のまま移した。読み込む順は logger_impl.h のとおり）
// LPUART1 links Linux and MCU. FIFO absorbs interrupt latency; RTS/CTS prevents
// either side overrunning the other. Configure before the first RPC handshake.
static void loggerBridgeSerialInit(){
 unsigned key=irq_lock();uint32_t cr1=LPUART1->CR1;
 LPUART1->CR1=cr1&~USART_CR1_UE;
 LPUART1->CR3|=USART_CR3_RTSE|USART_CR3_CTSE;
 LPUART1->CR1=cr1|USART_CR1_FIFOEN;irq_unlock(key);
}
