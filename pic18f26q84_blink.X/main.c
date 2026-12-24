#include <xc.h>
#include <stdint.h>

/* PIC18F26Q84, 28-pin package: external voltage inputs only (v11, 2026-12-24).
 * PRESS=pin15 RC4/ANC4, TEMP1=pin21 RB0/ANB0, TEMP2=pin22 RB1/ANB1,
 * BRAKE=pin16 RC5/ANC5 (AiM 0-2000 psi brake pressure, 0.5-4.5 V output).
 * No internal pull-ups or assumed external divider/sensor calibration.
 * UART RC6/RC7 115200; CAN RB2/RB3 500 kbit/s.
 * CAN 0x580, 10 Hz: three uint16 LE ADC codes, rail flags, version=1 (unchanged from v8).
 * CAN 0x581, 100 Hz: BRAKE uint16 LE ADC code, rail flags, sequence, busy count, version=1
 * (v9 sent it at 50 Hz; v10 matches the car's 100 Hz accelerator pedal frame 0x200).
 * Timer0 paces the 10 ms tick; UART output is buffered so it never delays sampling.
 * Each tick reads BRAKE; ticks 1/2 of every 10 also read TEMP1/TEMP2 (one each, so no
 * tick reads more than two inputs) and tick 2 queues 0x580.
 * PRESS is converted all the time the loop waits for the next tick, and 0x580 carries the
 * mean since the last 0x580 (about 100 ms). Up to v10 it was one 2.6 ms reading per 100 ms,
 * which caught the oil pressure ripple at a random phase (+-100 kPa steps at Fuji, 2026-12-19).
 * Legacy thermistor packet 0x600 is deliberately no longer transmitted.
 */
#define _XTAL_FREQ 64000000UL
#define INPUT_COUNT 3u
#define PRESS_ADC_CHANNEL 0x14u /* ANC4, pin 15. */
#define TEMP1_ADC_CHANNEL 0x08u /* ANB0, pin 21. */
#define TEMP2_ADC_CHANNEL 0x09u /* ANB1, pin 22. */
#define BRAKE_ADC_CHANNEL 0x15u /* ANC5, pin 16. */
#define DEFI_TICKS 10u          /* 0x580 every 10 ticks = 10 Hz. */
#define REPORT_PERIODS 5u       /* UART report every 5 x 0x580 = 0.5 s. */
#define UART_BUF_SIZE 1024u
#define ADC_MAX 4095u
#define ADC_LOW_MAX 4u
#define ADC_HIGH_MIN 4091u
#define NOMINAL_VDD_MV 5000UL /* Estimate only; actual VDD is not measured. */
#define CAN_FIFO_BASE 0x2600u
#define CAN_TX_BIT 2u
#define CAN_TX_PPS RB2PPS
#define CAN_TX_NAME "RB2"

/* Internal 64 MHz oscillator; no external oscillator required. */
#pragma config FEXTOSC = OFF
#pragma config RSTOSC = HFINTOSC_64MHZ
#pragma config CLKOUTEN = OFF
#pragma config PR1WAY = ON
#pragma config CSWEN = ON
#pragma config JTAGEN = OFF
#pragma config FCMEN = OFF
#pragma config FCMENP = OFF
#pragma config FCMENS = OFF

/* Reset and basic safety settings. */
#pragma config MCLRE = EXTMCLR
#pragma config PWRTS = PWRT_64
#pragma config MVECEN = OFF
#pragma config IVT1WAY = ON
#pragma config LPBOREN = OFF
#pragma config BOREN = SBORDIS
#pragma config BORV = VBOR_2P45
#pragma config ZCD = OFF
#pragma config PPS1WAY = ON
#pragma config STVREN = ON
#pragma config LVP = ON
#pragma config XINST = OFF

/* Watchdog disabled for this deterministic hardware test. */
#pragma config WDTCPS = WDTCPS_31
#pragma config WDTE = OFF
#pragma config WDTCWS = WDTCWS_7
#pragma config WDTCCS = SC

/* No boot block, protection, debugger, or boot-time CRC. */
#pragma config BBSIZE = BBSIZE_512
#pragma config BBEN = OFF
#pragma config SAFEN = OFF
#pragma config DEBUG = OFF
#pragma config WRTB = OFF
#pragma config WRTC = OFF
#pragma config WRTD = OFF
#pragma config WRTSAF = OFF
#pragma config WRTAPP = OFF
#pragma config BOOTPINSEL = RA4
#pragma config BPEN = OFF
#pragma config ODCON = OFF
#pragma config CP = OFF
#pragma config BOOTSCEN = OFF
#pragma config BOOTCOE = CONTINUE
#pragma config APPSCEN = OFF
#pragma config SAFSCEN = OFF
#pragma config DATASCEN = OFF
#pragma config CFGSCEN = OFF
#pragma config COE = CONTINUE
#pragma config BOOTPOR = OFF

static void uart_init(void)
{
    ANSELA &= (unsigned char)~0x01u;
    LATA &= (unsigned char)~0x01u;
    TRISA &= (unsigned char)~0x01u;

    PMD6bits.U1MD = 0;
    ANSELC &= (unsigned char)~0xC0u;
    LATCbits.LATC6 = 1;
    ODCONCbits.ODCC6 = 0;
    TRISCbits.TRISC6 = 0;
    TRISCbits.TRISC7 = 1;

    /* Interrupts are disabled; unlock PPS once, configure, then relock. */
    PPSLOCK = 0x55;
    PPSLOCK = 0xAA;
    PPSLOCKbits.PPSLOCKED = 0;
    RC6PPS = 0x20; /* Q84 TX1 output function (not the K42 value). */
    U1RXPPS = 0x17; /* RC7. */
    RB0PPS = 0; /* Remove any digital output assignment on voltage inputs. */
    RB1PPS = 0;
    RC4PPS = 0;
    RC5PPS = 0;
    CAN_TX_PPS = 0x46; /* CANTX -> MCP2561 TXD; keep the existing wire. */
    CANRXPPS = 0x0B; /* RB3. */
    PPSLOCK = 0x55;
    PPSLOCK = 0xAA;
    PPSLOCKbits.PPSLOCKED = 1;

    U1CON1 = 0;
    U1CON0 = 0xB0; /* BRGS=1, TXEN=1, RXEN=1, 8-bit asynchronous. */
    U1CON2 = 0x80; /* Continue after RX overflow; normal polarity, 1 stop. */
    U1BRG = 138; /* 64 MHz / (4 * 139) = 115107.9 baud, -0.08%. */
    U1CON1bits.ON = 1;
}

static void can_init(void)
{
    PMD2bits.CANMD = 0;
    ANSELB &= (uint8_t)~((1u << CAN_TX_BIT) | 0x08u);
    LATB |= (uint8_t)(1u << CAN_TX_BIT);
    TRISB &= (uint8_t)~(1u << CAN_TX_BIT);
    TRISBbits.TRISB3 = 1;

    C1CONHbits.ON = 1;
    C1CONT = 0x04;
    C1CONU = 0x90; /* Enable TX queue. */
    C1CONTbits.REQOP = 4; /* Configuration mode. */
    while (C1CONUbits.OPMOD != 4) { }

    C1FIFOBAL = (uint8_t)CAN_FIFO_BASE;
    C1FIFOBAH = (uint8_t)(CAN_FIFO_BASE >> 8);
    C1CONH = 0x87;
    C1CONL = 0x60;
    C1CONU = 0x10; /* TXQ enabled, TEF disabled, unlimited retries. */

    /* 64 MHz / (1 + 100 + 27) = 500 kbit/s, 78.9% sample point. */
    C1NBTCFGL = 0x1A; /* SJW = 27 TQ. */
    C1NBTCFGH = 0x1A; /* TSEG2 = 27 TQ. */
    C1NBTCFGU = 0x63; /* TSEG1 = 100 TQ. */
    C1NBTCFGT = 0x00; /* BRP = 1. */

    C1TXQCONL = 0x80; /* TX queue enabled. */
    C1TXQCONH = 0x04; /* Reset queue. */
    C1TXQCONU = 0x60; /* Unlimited retransmission, priority 0. */
    C1TXQCONT = 0x03; /* Four messages, 8-byte payload: 0x580 and 0x581 share a tick.
                       * 4 x 16 B at 0x2600 stays in the CAN buffer RAM above the
                       * compiler's data RAM (0x0500-0x24FF). */

    C1CONTbits.REQOP = 6; /* Classic CAN 2.0 normal mode. */
    while (C1CONUbits.OPMOD != 6) { }
    while (C1TXQCONHbits.FRESET) { }
}

static uint8_t rail_flags(const uint16_t adc[INPUT_COUNT])
{
    uint8_t flags = 0;
    uint8_t i;
    for (i = 0; i < INPUT_COUNT; ++i) {
        if (adc[i] <= ADC_LOW_MAX) flags |= (uint8_t)(1u << i);
        if (adc[i] >= ADC_HIGH_MIN) flags |= (uint8_t)(1u << (i + 3u));
    }
    return flags; /* Rail proximity only, NOT open/short detection. */
}

/* Queue one Classic CAN standard data frame with DLC 8. Returns 0 if the queue is full. */
static unsigned char can_send_frame(uint16_t id, const uint8_t data[8])
{
    volatile uint8_t *object;
    uint8_t i;
    if (!C1TXQSTALbits.TXQNIF) return 0;
    object = (volatile uint8_t *)(uintptr_t)C1TXQUA;
    if (object == 0) return 0;
    object[0] = (uint8_t)id; /* Standard identifier, bits 10:0. */
    object[1] = (uint8_t)((id >> 8) & 0x07u);
    object[2] = 0;
    object[3] = 0;
    object[4] = 8; /* DLC=8, Classic CAN standard data frame. */
    object[5] = 0;
    object[6] = 0;
    object[7] = 0;
    for (i = 0; i < 8u; ++i) object[8u + i] = data[i];
    C1TXQCONH = 0x03;
    return 1;
}

static unsigned char can_send_voltages(const uint16_t adc[INPUT_COUNT])
{
    uint8_t data[8];
    uint8_t i;
    for (i = 0; i < INPUT_COUNT; ++i) {
        data[2u*i] = (uint8_t)adc[i];
        data[2u*i + 1u] = (uint8_t)(adc[i] >> 8);
    }
    data[6] = rail_flags(adc);
    data[7] = 1; /* Voltage-only protocol version; no physical calibration. */
    return can_send_frame(0x580u, data);
}

/* 0x581: byte0..1 BRAKE ADC uint16 LE, byte2 bit0 <=4 / bit1 >=4091,
 * byte3 sequence (+1 every 10 ms tick, sent or not), byte4 frames dropped
 * because the queue was full (saturates at 255), byte5..6 zero, byte7 version 1. */
static unsigned char can_send_brake(uint16_t adc, uint8_t sequence, uint8_t busy_count)
{
    uint8_t data[8];
    data[0] = (uint8_t)adc;
    data[1] = (uint8_t)(adc >> 8);
    data[2] = (uint8_t)((adc <= ADC_LOW_MAX ? 0x01u : 0u) |
                        (adc >= ADC_HIGH_MIN ? 0x02u : 0u));
    data[3] = sequence;
    data[4] = busy_count;
    data[5] = 0;
    data[6] = 0;
    data[7] = 1; /* Voltage-only protocol version; no physical calibration. */
    return can_send_frame(0x581u, data);
}

/* UART output goes through a ring buffer and is drained while waiting for the
 * next tick, so a long report never shifts the 100 Hz sampling. Overflow drops
 * characters (counted) instead of blocking. */
static char uart_buf[UART_BUF_SIZE];
static uint16_t uart_head;
static uint16_t uart_tail;
static uint16_t uart_dropped;

static void uart_putc(char c)
{
    uint16_t next = (uint16_t)((uart_head + 1u) % UART_BUF_SIZE);
    if (next == uart_tail) {
        if (uart_dropped != 0xFFFFu) ++uart_dropped;
        return;
    }
    uart_buf[uart_head] = c;
    uart_head = next;
}

static void uart_service(void)
{
    while (uart_tail != uart_head && !U1FIFObits.TXBF) {
        U1TXB = (unsigned char)uart_buf[uart_tail];
        uart_tail = (uint16_t)((uart_tail + 1u) % UART_BUF_SIZE);
    }
}

static void uart_puts(const char *text)
{
    while (*text) uart_putc(*text++);
}

static void uart_put_uint32(uint32_t value)
{
    char digits[10];
    unsigned char count = 0;

    do {
        digits[count++] = (char)('0' + (value % 10u));
        value /= 10u;
    } while (value != 0u);
    while (count != 0u) uart_putc(digits[--count]);
}

/* One line, built in three parts so no tick spends long on it. */
static void report_can_diagnostics(uint8_t part)
{
    if (part == 0u) {
    uart_puts("CAN op=");uart_put_uint32(C1CONUbits.OPMOD);
    uart_puts(" txerr=");uart_put_uint32(C1TRECH);
    uart_puts(" rxerr=");uart_put_uint32(C1TRECL);
    uart_puts(" trecu=");uart_put_uint32(C1TRECU);
    uart_puts(" txq=");uart_put_uint32(C1TXQSTAL);
    uart_puts(" req=");uart_put_uint32(C1TXQCONH);
    uart_puts(" ua=");uart_put_uint32(C1TXQUA);
    } else if (part == 1u) {
    uart_puts(" conl=");uart_put_uint32(C1CONL);
    uart_puts(" conh=");uart_put_uint32(C1CONH);
    uart_puts(" conu=");uart_put_uint32(C1CONU);
    uart_puts(" cont=");uart_put_uint32(C1CONT);
    uart_puts(" rb3=");uart_put_uint32(PORTBbits.RB3);
    uart_puts(" nmsg=");uart_put_uint32((uint16_t)C1BDIAG1L | ((uint16_t)C1BDIAG1H<<8));
    uart_puts(" qsize=");uart_put_uint32(C1TXQCONT);
    } else {
    uart_puts(" qcfg=");uart_put_uint32(C1TXQCONU);
    uart_puts(" qenable=");uart_put_uint32(C1TXQCONL);
    uart_puts(" diag1u=");uart_put_uint32(C1BDIAG1U);
    uart_puts(" diag1t=");uart_put_uint32(C1BDIAG1T);
    uart_puts(" txpps=");uart_put_uint32(CAN_TX_PPS);
    uart_puts(" rxpps=");uart_put_uint32(CANRXPPS);
    uart_puts(" tris=");uart_put_uint32(TRISB);
    uart_puts(" ansel=");uart_put_uint32(ANSELB);
    uart_puts("\r\n");
    }
}

static void adc_init(void)
{
    PMD3bits.ADCMD = 0;
    TRISCbits.TRISC4 = 1;
    ANSELCbits.ANSELC4 = 1;
    WPUCbits.WPUC4 = 0;
    TRISCbits.TRISC5 = 1; /* BRAKE, pin 16: analog input, no weak pull-up. */
    ANSELCbits.ANSELC5 = 1;
    WPUCbits.WPUC5 = 0;
    TRISB |= 0x03u;
    ANSELB |= 0x03u;
    WPUB &= (uint8_t)~0x03u;
    ADPCH = PRESS_ADC_CHANNEL;
    ADREF = 0x00;  /* VDD/VSS reference. Absolute voltage needs the actual VDD. */
    ADCLK = 31;    /* FOSC/64 = 1 MHz ADC clock at 64 MHz FOSC. */
    ADACQ = 64;    /* 64 ADC clocks of acquisition time. */
    ADCON1 = 0x00;
    ADCON2 = 0x00; /* Basic single conversion mode. */
    ADCON3 = 0x00;
    ADCON0 = 0x84; /* ADC on, right justified, FOSC/ADCLK, single conversion. */
}

static uint16_t adc_convert(void)
{
    ADCON0bits.GO = 1;
    while (ADCON0bits.GO) { }
    return (uint16_t)(ADRES & 0x0FFFu);
}

static void adc_select(uint8_t channel)
{
    ADPCH = channel;
    __delay_us(100); /* Allow the new external source to settle after mux switch. */
    (void)adc_convert(); /* Discard the first conversion after changing channel. */
}

static uint16_t adc_read_average(uint8_t channel)
{
    uint32_t sum = 0;
    unsigned char index;

    adc_select(channel);
    for (index = 0; index < 32u; ++index) sum += adc_convert();
    return (uint16_t)((sum + 16u) / 32u);
}

/* PRESS conversions since the last 0x580. About 1000 per 100 ms, so the sum stays far
 * below 2^32 (it would take more than a million). */
static uint32_t press_sum;
static uint16_t press_count;

/* One PRESS conversion (about 0.08 ms); the PRESS channel must be selected. */
static void press_sample(void)
{
    if (press_count == 0xFFFFu) return;
    press_sum += adc_convert();
    ++press_count;
}

/* Mean PRESS code since the last call. With no conversion at all, read it once. */
static uint16_t press_take(void)
{
    uint16_t mean;
    if (press_count == 0u) return adc_read_average(PRESS_ADC_CHANNEL);
    mean = (uint16_t)((press_sum + press_count / 2u) / press_count);
    press_sum = 0;
    press_count = 0;
    return mean;
}

static uint16_t nominal_millivolts(uint16_t adc)
{
    return (uint16_t)(((uint32_t)adc * NOMINAL_VDD_MV + ADC_MAX / 2u) / ADC_MAX);
}

static void report_voltage(const char *name, uint16_t adc)
{
    uart_puts(name);
    uart_puts(" adc=");
    uart_put_uint32(adc);
    uart_puts(" mv_nominal=");
    uart_put_uint32(nominal_millivolts(adc));
    uart_puts(" status=");
    uart_puts(adc <= ADC_LOW_MAX ? "LOW_RAIL" :
              adc >= ADC_HIGH_MIN ? "HIGH_RAIL" : "UNQUALIFIED");
    uart_puts("\r\n");
}

/* Timer0 8-bit mode: FOSC/4 = 16 MHz, prescaler 1:256 = 62.5 kHz,
 * period TMR0H+1 = 125 counts = 2 ms, postscaler 1:5 -> TMR0IF every 10 ms.
 * Interrupts stay disabled; the flag is polled. */
static void tick_init(void)
{
    PMD1bits.TMR0MD = 0;
    T0CON0 = 0x00;
    T0CON1 = 0x48; /* CS=FOSC/4, synchronous, CKPS=1:256. */
    TMR0H = 124u;
    TMR0L = 0;
    PIR3bits.TMR0IF = 0;
    T0CON0 = 0x84; /* EN=1, 8-bit, OUTPS=1:5. */
}

void main(void)
{
    uint8_t defi_tick = 0;
    uint8_t report_cycle = 1; /* 0 = report after this 0x580. */
    uint16_t adc[INPUT_COUNT] = {0, 0, 0};
    uint8_t brake_seq = 0;
    uint8_t brake_busy = 0;
    uint16_t brake = 0;
    unsigned char brake_sent = 0;
    unsigned char sent = 0;
    uart_init();
    adc_init();
    can_init();
    tick_init();
    uart_puts("READY PIC18F26Q84 VOLTAGE4 v11 PRESS_RC4 TEMP1_RB0 TEMP2_RB1 BRAKE_RC5 "
              "NO_PULLUPS VDD_NOMINAL_5000mV CANTX_RB2 CANRX_RB3 CAN500 ID580_10HZ ID581_100HZ\r\n");
    adc_select(PRESS_ADC_CHANNEL);
    while (1) {
        while (!PIR3bits.TMR0IF) {
            uart_service();
            press_sample();
        }
        PIR3bits.TMR0IF = 0;

        brake = adc_read_average(BRAKE_ADC_CHANNEL); /* BRAKE, pin 16. */
        brake_sent = can_send_brake(brake, brake_seq, brake_busy);
        if (!brake_sent && brake_busy != 0xFFu) ++brake_busy;
        ++brake_seq;

        /* At most one more input per tick (each read is about 2.6 ms); the rest of
         * the tick goes to PRESS. */
        if (defi_tick == 1u) adc[1] = adc_read_average(TEMP1_ADC_CHANNEL);
        else if (defi_tick == 2u) {
            adc[2] = adc_read_average(TEMP2_ADC_CHANNEL);
            adc[0] = press_take();
            sent = can_send_voltages(adc);
            if (++report_cycle == REPORT_PERIODS) report_cycle = 0;
        } else if (report_cycle == 0u) {
            /* The report takes several ms to build, so it is spread over ticks 3 to 7. */
            if (defi_tick == 3u) {
                report_voltage("PRESS", adc[0]);
                report_voltage("TEMP1", adc[1]);
                report_voltage("TEMP2", adc[2]);
                report_voltage("BRAKE", brake);
            } else if (defi_tick == 4u) {
                uart_puts("VOLTAGE can_0x580=");
                uart_puts(sent ? "queued" : "busy");
                uart_puts(" can_0x581=");
                uart_puts(brake_sent ? "queued" : "busy");
                uart_puts(" brake_busy=");
                uart_put_uint32(brake_busy);
                uart_puts(" uart_dropped=");
                uart_put_uint32(uart_dropped);
                uart_puts("\r\n");
            } else if (defi_tick >= 5u && defi_tick <= 7u) {
                report_can_diagnostics((uint8_t)(defi_tick - 5u));
            }
        }
        if (++defi_tick == DEFI_TICKS) defi_tick = 0;
        adc_select(PRESS_ADC_CHANNEL);
    }
}
