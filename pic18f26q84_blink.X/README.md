# PIC18F26Q84 voltage-input firmware (v11, 2026-12-24, not programmed yet; v10, v9 and v8 below)

## v11: oil pressure averaged over 100 ms (2026-12-24, built and simulated, NOT programmed)

Up to v10, PRESS was one 2.6 ms reading (32 conversions) every 100 ms. One engine
revolution at 5,000 rpm is 12 ms, so if the pressure pulsates each reading lands on a
random phase. In the 2026-12-19 Fuji log `OilPress` stepped by about +-100 kPa, more
with engine speed, on the straights as well (`task_sugo_20261108_breakdown.md` SG-4-3).

- PRESS is now converted all the time the main loop waits for the next tick, and 0x580
  carries the mean since the last 0x580. Reading it once per 10 ms tick was not enough:
  at 6,000 rpm a revolution is also 10 ms, so ten readings would share one phase.
  Calculated share of a 1st-order (once per revolution) sine left in the output, mean /
  worst over 4,000-7,500 rpm: v10 0.90 / 0.95, once per tick 0.25 / 0.90, v11 0.14 / 0.38.
  Electrical noise is averaged the same way.
- Both frames, their rates and the TEMP/BRAKE readings are unchanged; the logger needs no
  change. PRESS is now the mean of the last 100 ms (about 50 ms older). When the
  key is turned off, one frame can hold a mean of the pressure and 0 V.
- The UART report (every 0.5 s, same text) is spread over ticks 3 to 7. Building it takes
  about 7.7 ms; in one tick with real ADC times it would overrun 10 ms.
- Banner: `... VOLTAGE4 v11 ...`.

Build: XC8 v3.10, program 3,832 B (5.8 %), data 1,110 B (13.5 %). HEX SHA-256
`0448AC1D84776CFDBFA25982FA558D61E49F89ADBF5824728A63D0EC239B640F`.
Simulator (copy without `can_init()`): 62 ticks of 9.98-10.02 ms including the report, no
UART text dropped; 2.0 / 1.0 / 3.0 / 0.5 V on PRESS / TEMP1 / TEMP2 / BRAKE read 1638 / 819 /
2457 / 409, and PRESS followed to 3276 at 4.0 V. The simulator converts faster than the chip
(about 20 us against 78 us), so the time left per tick is calculated: the longest is about
5.4 ms (BRAKE + one TEMP). Not checked: the real chip, CAN, and whether the ripple shrinks.
Before programming, read back and compare with v10 (`outputs/sensorhub_20261224_v11_press/`
has `v10.hex`, `main_v10.c` and `v11.hex`).


## v10: brake pressure at 100 Hz (2026-12-18, programmed the same day)

The user asked for the brake pressure at the same rate as the car's accelerator
pedal and brake switch frame 0x200 (100 Hz; throttle 0x240 is only 10 Hz, measured
on the 2026-12-13 SD). Only the timing changes; both frames keep the v9 layout,
so the logger's `brake_press` decoder needs no change.

- Timer0 period 125 counts (TMR0H = 124) with the same 1:256 prescaler and 1:5
  postscaler: a 10 ms tick. 0x581 every tick = 100 Hz (byte 3 now counts 10 ms ticks).
- PRESS, TEMP1 and TEMP2 are read on ticks 0, 1 and 2 of every ten (one each) and
  0x580 is queued on tick 2, still 10 Hz. Reading all three in one tick with BRAKE
  (about 2.6 ms each) would overrun 10 ms. The three Defi readings are now up to
  20 ms apart instead of together.
- UART report still every 0.5 s. Banner: `... VOLTAGE4 v10 ... ID580_10HZ ID581_100HZ`.
- CAN2 load: 110 frames/s (was 60).

Build: XC8 v3.10, program 3,598 B (5.5 %), data 1,104 B (13.5 %). HEX SHA-256
`A234BCD85FF58A1AB0AB84A3A8059055451B88589B82ECDC5730914AC1C208AA`.
Simulator (copy without `can_init()`): 60 consecutive ticks were 160,000
instruction cycles each (10.0 ms at 16 MIPS, within 1 us), including the report tick.
The v9 source and HEX are in `outputs/sensorhub_20261218_v9_brake/` (`main_v9.c`, `v9.hex`).

**2026-12-18 programming**: the read-back matched the v9 HEX byte for byte
(`readback_before_v10.hex`); v10 programmed and verified, Snap back to CMSIS-DAP.
UART: `brake_busy=0`, CAN txerr 0. The logger received CAN2 at 110.0 frames/s.
With the ignition on (CAN1 about 700 frames/s) the logger's `can_overflow` rose by
about 0.2 % of CAN2 frames and a similar count on CAN1 over 60 s: the logger cannot
always keep up, not a PIC problem. v9's `brake_busy=255` before programming came from
the CAN cable being off during the wiring work.


## v9: brake pressure on pin 16 (2026-12-18, programmed the same day; superseded by v10)

Adds a fourth input for the NCEC brake pressure sensor (AiM `X05PSA02000P18K`,
0-2000 psi, 0.5-4.5 V out, powered from 12 V outside the hub; see
`docs/design/brake_pressure_harness_ncec.md`). The user wired its signal to
**pin 16**. Everything v8 sends is unchanged, byte for byte.

| Signal | PIC physical pin | GPIO / ADC selector |
| --- | --- | --- |
| BRAKE | 16 | RC5 / ANC5 / 0x15 |

Same ADC handling as the other inputs (no weak pull-up, VDD reference,
discard one conversion, 32-sample average). No pressure conversion in the PIC.

New CAN frame: standard ID **0x581**, DLC 8, **50 Hz** (brake traces need more
than 10 Hz). 0x580 stays at 10 Hz.

| Bytes | Meaning |
| --- | --- |
| 0..1 | BRAKE unsigned 12-bit ADC code, uint16 little-endian |
| 2 | bit0: ADC <=4, bit1: ADC >=4091 (rail proximity only); other bits 0 |
| 3 | sequence, +1 every 20 ms tick whether the frame was queued or not (gaps = drops) |
| 4 | frames not queued because the TX queue was full, since reset (saturates at 255) |
| 5..6 | 0 |
| 7 | payload version 1 |

With a direct connection (no divider) and VDD = 5.000 V:
V = ADC x 5 / 4095, P[psi] = (V - 0.5) x 500, P[bar] = (V - 0.5) x 34.47,
i.e. P[bar] = ADC x 0.04209 - 17.24. The sensor is not ratiometric to the PIC's
VDD, so a VDD error shows up directly in the pressure (1 % of VDD is about
1.5 bar at 4.5 V). Below about 0.45 V (ADC < ~370) means no supply or a broken wire.

Other changes:

- Timer0 (FOSC/4, 1:256, period 250, postscaler 1:5) paces a 20 ms tick by
  polling TMR0IF; interrupts stay disabled. Each tick reads BRAKE and queues 0x581;
  every 5th tick also reads PRESS/TEMP1/TEMP2 and queues 0x580.
- UART output goes through a 1024-byte ring buffer drained while waiting for
  the next tick, so the 0.5 s report no longer stalls sampling. The report adds a
  `BRAKE adc=...` line and `can_0x581=`, `brake_busy=`, `uart_dropped=` fields.
  Banner: `READY PIC18F26Q84 VOLTAGE4 v9 ... ID580_10HZ ID581_50HZ`.
- TX queue grows from 2 to 4 objects (still at 0x2600, above the compiler's
  data RAM 0x0500-0x24FF; `uart_buf` was placed at 0x2100-0x24FF).
- `build.ps1` also finds XC8 v3.10 and the DFP inside MPLAB X 6.35 (this PC).

Build: XC8 v3.10 / PIC18F-Q_DFP 1.30.487, program 3,560 B (5.4 %), data
1,098 B (13.4 %). HEX SHA-256
`4DBF4D887A910A17A001E442CD30139A152D39118606EA19A1F658417F9DD1DF`.

Checked in the MPLAB X simulator (a copy with `can_init()` removed, because the
simulator does not model the CAN mode change): 30 consecutive ticks were
320,000 instruction cycles each (= 20.0 ms at 16 MIPS, within 1 us), including
the tick that writes the UART report. **Not yet checked on hardware**: pin 16
readings, 0x581 reception and rate on the logger, CAN2 overflow.

**2026-12-18 programming**: read back the device first (it matched the v8 HEX
byte for byte; `outputs/sensorhub_20261218_v9_brake/readback_before_v9.hex`), then
programmed and verified v9 with MPLAB IPE 6.35 and returned the Snap to CMSIS-DAP
(COM5 on this PC). UART: `BRAKE adc=457..479` with the pedal released, CAN txerr 0,
`brake_busy=0`. The logger's CAN2 count rose by 60.2 frames/s (10 + 50) and
`can_overflow` stayed at 1 for 30 s. With the pedal pressed the logger's `BrakePress`
rose to 6-20 bar and fell back to about 2.3 bar on release.

Rollback: the v8 source and HEX (SHA-256 `F4238F83...6E6E`) are saved in
`outputs/sensorhub_20261218_v9_brake/v8/`. Read back and save the device
before programming, as for v8 below.

## v8 (2026-11-01)


## v8 files published on 2026-11-03

- Source: [main.c](main.c)
- Ready-to-program HEX: [pic18f26q84_blink.X.production.hex](dist/default/production/pic18f26q84_blink.X.production.hex)
- UNO Q handoff: [Defi voltage-input handoff](../UNOQ_Defi電圧入力対応_引継ぎ.md)
- HEX SHA-256: `F4238F8361CE4D4A2475EC8BCACC12AB2C6E32A040AD6FC2DE612291688B6E6E`

The published HEX matches the original handoff hash. On 2026-11-03 its Intel
HEX record checksums and embedded `VOLTAGE3 v8` banner were verified. XC8 was
unavailable in the publishing environment, so the existing HEX was preserved
without rebuilding. Publication does not mean the PIC has been programmed or
that v8 has passed hardware validation. The latest GitHub UNO Q receiver
changes were retained when publishing these files.

Current wiring supersedes the historical thermistor bench configuration below.
Only the PIC firmware project is changed; KiCad and logger software are untouched.

| Signal | PIC physical pin (28-pin package) | GPIO / ADC selector |
| --- | --- | --- |
| PRESS | 15 | RC4 / ANC4 / 0x14 |
| TEMP1 | 21 | RB0 / ANB0 / 0x08 |
| TEMP2 | 22 | RB1 / ANB1 / 0x09 |

All three pins are analog inputs with weak pull-ups disabled. No internal
pull-up, resistance measurement, thermistor conversion, or pressure calibration
is applied. External pull-ups and sensors are currently absent: a floating
input can produce any ADC value, including apparently plausible values. The
firmware cannot identify an open circuit without an external bias network.
HIGH_RAIL and LOW_RAIL report only rail proximity, never a confirmed open/short.

ADC: 12 bit, VDD/VSS reference, 100 us mux settling, one discarded conversion,
then 32-sample rounded average per channel. UART reports nominal millivolts as
round(ADC * 5000 / 4095); actual input voltage is ADC * actual VDD / 4095.
VDD is not measured, so nominal millivolts are an estimate, not a calibrated
absolute voltage. Unknown external pull-up values and pressure transfer curves
are deliberately not inferred from the Defi gauge's display ranges.

## Output

CAN: Classic CAN, 500 kbit/s, RB2 pin23 TX / RB3 pin24 RX unchanged.
Standard ID **0x580**, DLC 8, approximately 10 Hz. This uses the Defi accessory
allocation in `sensorhub_generic_spec.md`, not its generic discovery protocol.

| Bytes | Meaning |
| --- | --- |
| 0..1 | PRESS unsigned 12-bit ADC code in uint16 little-endian |
| 2..3 | TEMP1 unsigned ADC code, same format |
| 4..5 | TEMP2 unsigned ADC code, same format |
| 6 | bits 0/1/2: PRESS/TEMP1/TEMP2 <=4; bits 3/4/5: >=4091; bits 6/7 zero |
| 7 | Voltage-only payload version 1; no physical-unit calibration |

Legacy oil-temperature ID **0x600 is no longer sent**: the old OilTemp decoder
must not interpret an uncalibrated voltage as temperature. The existing logger
has not been configured for 0x580 by this change. Three readings arrive together
in one frame, so a two-object transmit queue does not drop the third channel.
UART RC6 pin17 TX / RC7 pin18 RX stays at 115200 8N1. Every five cycles it emits
PRESS/TEMP1/TEMP2 adc=... mv_nominal=... status=UNQUALIFIED|LOW_RAIL|HIGH_RAIL,
then enqueue state and CAN diagnostics. `queued` does not prove CAN reception.
The historical `read_thermistor.py` parser is not compatible with v8 output;
use a plain serial terminal for voltage reports.

## Build and validation

Run `build.ps1` with XC8 4.00 / PIC18F-Q_DFP 1.30.487 to generate
`dist/default/production/pic18f26q84_blink.X.production.hex`.
`program.ps1` builds, programs and verifies through Snap in MPLAB mode.
This revision was built successfully; host tests exercised the actual packet
encoder, queue-busy/null-address behavior, all rail boundaries, and nominal
voltage monotonicity for all 4096 ADC codes. No device programming or hardware
voltage accuracy/CAN-reception validation was performed for v8.

Defi reference: https://defi.nippon-seiki.co.jp/wp-content/uploads/2025/03/manual_dinstyle21_98.pdf

## 2026-11-03 programming

- Programmed this v8 HEX (SHA-256 `F4238F83...6E6E`) with MPLAB IPE 6.35 through the
  Snap in MPLAB mode, then returned the Snap to CMSIS-DAP. Device ID 0xa300;
  program and verify succeeded.
- Before programming, the device was read back and matched the v7 HEX exactly.
  Readback, IPE logs and the first UART output are in
  `outputs/sensorhub_20261103_v8_flash/`.
- UART: PRESS adc=0 (LOW_RAIL, not wired yet), TEMP1 about 2.02 V, TEMP2 about
  2.15 V with the Defi temperature harnesses attached; CAN txerr/rxerr 0.
  LoggerV2 received 0x580 at about 9.3 Hz with no CAN2 overflow increase.
- `snap_uart_setup/Set-SnapFirmware.ps1` now finds the switcher under
  `%LOCALAPPDATA%` and no longer aborts midway in Windows PowerShell 5.1.

## Historical evidence (earlier firmware, superseded)

## 2026-10-19 hardware check

- Built v4 with XC8 4.00 / Q_DFP 1.30.487, programmed PIC18F26Q84 device
  ID 0xa300, and completed full IPE verification successfully.
- Restored Snap CMSIS-DAP mode and read COM16 for 10 seconds: 21/21 reports
  were `OPEN_OR_OVER_RANGE`, ADC 4093..4095 with J3 open.
- The schematic SHA-256 stayed
  `38E444C0D34F06A30F4A4C307D943FD223C3B9A5FA1BDD29C8716BE65AD016D4`.
- Temperature with an attached thermistor and CAN ACK/logger reception were
  not verified. UNO Q serial 3263089125 was intermittently offline/absent in
  ADB after USB reconnection; logger firmware/configuration were not changed.
- Evidence, previous source/HEX, and the deployed v4 HEX are in
  `outputs/sensorhub_20261019/` at repository root.

### Follow-up: OilTemp registration and V6 fault reporting

OilTemp was registered on LoggerV2 CAN2 ID 0x600 with the explicit
`sensorhub_oiltemp` decoder. EcoCapture web/native displays Japanese fault
labels; RaceCapture has an added OilTemp/Open/State dashboard and receives
the auxiliary channels through RCP. Other dashboards and CAN definitions
were preserved. Decoder/RCP/server tests passed (11 + 5 + 21 tests).

Initially no frames reached LoggerV2 while trying the schematic's RB0 TX.
The PIC's recorded NBIT0ERR/TXBOERR indicates failed dominant-bit feedback.
A temporary 20 us GPIO probe before PPS setup read RB3 high in all three
phases (idle/high, TXD low, released/high: result 7; expected 5). PPS readback
was TX=0x46/RX=0x0b, TRISB=0xfe, ANSELB=0xf6. The probe was removed from
the final V6 release. Check PIC pin21 -> MCP2561 pin1, MCP2561 pin4 -> PIC
pin24, and MCP2561 power/GND/STBY (pins3/2/8). The user confirmed the CAN
cable, termination, and CAN-cable power supply to the PIC.

The user then asked to retain the earlier physical wiring. Selecting RB2 TX
and RB3 RX in V7 restored real CAN2 reception, with no physical wire changes.
The actual logger received OPEN packets: OilTemp=null, OilTempState=1,
OilTempOpen=1, and EcoCapture displayed オープン. The 0x2600 FIFO-base fix
is also required; the old 0x3800 base was outside this PIC's implemented RAM.
Normal/open/short/malformed/timeout transitions were verified with packet-level
tests; a physical thermistor temperature and a physical short remain unverified.
Follow-up evidence and
backups are in `outputs/sensorhub_20261019/oiltemp_status/`; the logger-side
backup is `/home/arduino/sensorhub-oiltemp-backup-20261019/`.
