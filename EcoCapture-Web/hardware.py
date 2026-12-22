"""Decode actual MCU register snapshots; missing/stale measurements stay null."""
import struct
import math
from collections import deque
from models import CHANNELS
from imu_mount import ImuMount
from gnss_clock import gps_base

OILTEMP_STATES = {0:'正常', 1:'オープン', 2:'短絡', 3:'データ異常', 4:'通信途絶'}
# PIC v8 voltage inputs: the pull-ups and the pressure curve are not known yet,
# so a good frame is "uncalibrated", and the rail flags never mean open/short.
DEFIVOLT_STATES = {0:'未校正', 1:'下限付近', 2:'上限付近', 3:'データ異常', 4:'通信途絶'}
# PIC v9 brake pressure (CAN2 0x581, 2026-12-18): AiM 0-2000 psi, 0.5 V at 0 psi and 4.5 V at
# 2000 psi, wired straight to pin 16. Below 0.45 V the sensor has no supply or a broken wire;
# above 4.6 V the signal is shorted high (2000 psi is far beyond any braking). Either way the
# reading is not a pressure. ADC codes at the nominal 5.000 V VDD.
# The PIC measures against its own supply, which is lower than 5 V: it reads a voltage 1.1088 times high (the Defi
# unit's 5 V reads as 5.544 V, docs/research/defi_sensor_curves_research.md 3-3; the AiM zero 0.5 V read 0.558 V and
# the Defi pressure zero 0.58 V read 0.651 V). The AiM sensor runs on 12 V and puts out absolute volts, so its top,
# 4.5 V at 2000 psi, reads 4.99 V = ADC 4086, next to the rail (2026-12-19; was 3767 = 4.6 V read, about 126 bar).
# Nothing above it is a pressure the sensor can tell, and at the rail a real over-range stamp cannot be told from a
# short, so everything above it is held at the top with code 2.
BRAKE_STATES = {0:'正常', 1:'電源なし・断線', 2:'上限超え', 3:'データ異常', 4:'通信途絶'}
PIC_READS_HIGH = 5.544 / 5
BRAKE_ADC_LOW = 369    # ADC < 369 is below 0.4505 V read (0.406 V at the sensor, its 0 psi is 0.5 V)
BRAKE_ADC_HIGH = 4086  # ADC > 4086 is above 4.5 V at the sensor (2000 psi)
# Defi oil pressure (PDF00703S on PRESS of the PIC frame 0x580, wired 2026-12-18). The sensor is fed by the Defi
# unit's 5 V, which comes with the ignition: with the key on and the engine stopped it reads 0.651 V (0 kPa, ADC 533),
# with the key off about 0 V, and for about a second at key-off it falls through every voltage in between. Below
# 0.45 V is no pressure (no supply or a broken wire), so it stays empty instead of logging -45 to -147 kPa.
# At the rail (ADC >= 4091) it is not a pressure either (the sensor's range ends near 4.5 V of its own supply).
DEFIPRESS_STATES = {0:'正常', 1:'電源なし・断線', 2:'上限超え', 3:'データ異常', 4:'通信途絶'}
DEFI_PRESS_ADC_LOW = 369  # ADC < 369 is below 0.4505 V
STATE_LABELS = {'sensorhub_oiltemp':OILTEMP_STATES, 'defi_volt':DEFIVOLT_STATES, 'brake_press':BRAKE_STATES,
                'defi_press':DEFIPRESS_STATES}

def pvt_utc_second(nav, itow):
    """gnss_utc of one NAV-PVT, to the second ('...:SSZ'). Readers add itow%1000 ms for the fraction (podium.py
    utc_milliseconds, lap.py, overlay_rec.c), so the second must be the one that fraction belongs to. The receiver's
    sec field is rounded, with the rest in nano (signed): while its clock is coasting (no fix, e.g. a tunnel, 2026-12-10)
    a solution at 09.999 comes as sec 10, nano -1 ms, iTOW ...999, and sec + iTOW's fraction was 10.999, 1 s ahead."""
    from datetime import datetime, timedelta, timezone
    year=struct.unpack_from('<H',nav,4)[0];nano=struct.unpack_from('<i',nav,16)[0]
    text=f'{year:04}-{nav[6]:02}-{nav[7]:02}T{nav[8]:02}:{nav[9]:02}:{nav[10]:02}Z'
    fraction=itow%1000/1000;shift=0
    if fraction-nano/1e9>.5:shift=-1     # 10 with nano -1 ms and fraction .999 is 09.999
    elif nano/1e9-fraction>.5:shift=1
    if not shift:return text
    try:
        stamp=datetime(year,nav[6],nav[7],nav[8],nav[9],nav[10],tzinfo=timezone.utc)+timedelta(seconds=shift)
    except ValueError:return text        # a leap second (sec 60) or a broken date: leave it as the receiver wrote it
    return stamp.strftime('%Y-%m-%dT%H:%M:%SZ')

def unpack_take(raw):
    """logger.take from firmware since SP-21 (2026-12-07): bytes, not JSON with hex (logger_impl.h take()).
    [1][rows length u16][rows][CAN]; row [seq u32][ms u32][n u8][n bytes], CAN [ms u32][id u32][flags u8][n u8][n bytes]
    (flags: channel | extended<<2 | rtr<<3), little-endian. Returns the JSON form the older firmware sent."""
    raw=bytes(raw)
    if len(raw)<3 or raw[0]!=1:raise ValueError('Unknown logger.take format')
    end=3+(raw[1]|raw[2]<<8)
    if end>len(raw):raise ValueError('Truncated logger.take rows')
    rows=[];can=[];at=3
    while at<end:
        if at+9>end:raise ValueError('Truncated logger.take row')
        seq,stamp,n=struct.unpack_from('<IIB',raw,at);at+=9
        if at+n>end:raise ValueError('Truncated logger.take row')
        rows.append([seq,stamp,raw[at:at+n].hex()]);at+=n
    while at<len(raw):
        if at+10>len(raw):raise ValueError('Truncated logger.take CAN frame')
        stamp,can_id,flags,n=struct.unpack_from('<IIBB',raw,at);at+=10
        if n>8 or at+n>len(raw):raise ValueError('Truncated logger.take CAN frame')
        can.append([stamp,flags&3,can_id,(flags>>2)&1,(flags>>3)&1,raw[at:at+n].hex()]);at+=n
    return {'rows':rows,'can':can}

def oiltemp_packet(raw):
    """Legacy PIC 0x600: int16 centi-C, uint16 ADC, uint32 ohms, all LE.

    -32768 is reserved for a fault, never a temperature. Check the full
    fault signature so a truncated/corrupt frame cannot become a valid value.
    """
    if len(raw) != 8:
        return None, 3
    temp, adc, resistance = struct.unpack('<hHI', raw)
    if temp == -32768:
        if 4091 <= adc <= 4095 and resistance == 0xffffffff:
            return None, 1
        if adc <= 4 and resistance == 0:
            return None, 2
        return None, 3
    if not 4 < adc < 4091 or not 0 < resistance < 0xffffffff:
        return None, 3
    return temp * .01, 0

def defivolt_packet(raw, byte_offset):
    """PIC v8 0x580: PRESS/TEMP1/TEMP2 ADC uint16 LE at 0/2/4, rail flags, version 1.

    Byte 6 bits 0-2 mark ADC <= 4 and bits 3-5 ADC >= 4091 (same order); the
    whole frame is checked so one corrupt field cannot pass as a voltage.
    """
    if len(raw) != 8 or raw[7] != 1 or raw[6] & 0xc0:
        return None, 3
    adcs = struct.unpack_from('<3H', raw)
    for i, adc in enumerate(adcs):
        if adc > 4095 or bool(raw[6] >> i & 1) != (adc <= 4) or bool(raw[6] >> (3+i) & 1) != (adc >= 4091):
            return None, 3
    adc = adcs[byte_offset // 2]
    return adc, 1 if adc <= 4 else 2 if adc >= 4091 else 0


def brake_packet(raw):
    """PIC v9 0x581: BRAKE ADC uint16 LE at 0, rail flags, sequence, busy count, 0, 0, version 1.

    Byte 2 bit 0 marks ADC <= 4 and bit 1 ADC >= 4091; bytes 3-4 are diagnostics
    (any value). The whole frame is checked so one corrupt field cannot pass as a pressure.
    Above the sensor's range (code 2) the ADC is held at BRAKE_ADC_HIGH, so the log and the
    video gauge stay at the top instead of going blank during the hardest stops (2026-12-18:
    a full stamp went above the old line for about 3.4 s). The rail (ADC >= 4091) is held there
    too: the sensor's top already sits next to it, so a hard stamp reaches it (until 2026-12-19
    it was empty, taken for a short to the supply).
    """
    if len(raw) != 8 or raw[7] != 1 or raw[2] & 0xfc or raw[5] or raw[6]:
        return None, 3
    adc = struct.unpack_from('<H', raw)[0]
    if adc > 4095 or bool(raw[2] & 1) != (adc <= 4) or bool(raw[2] >> 1 & 1) != (adc >= 4091):
        return None, 3
    if adc < BRAKE_ADC_LOW:return adc, 1
    if adc > BRAKE_ADC_HIGH:return BRAKE_ADC_HIGH, 2
    return adc, 0


# The battery as the ECU sees it (2026-12-03): the ECU's answer to OBD mode 01 PID 42 (control module voltage),
# a single frame 04 41 42 A B from 0x7E8 on CAN1, volts = (256 A + B) / 1000 (SAE J1979). The STM32 asks it
# (firmware/ecologger_v2/obd_query.h): once a second from the 2026-12-03 firmware, before that only in the
# snapshot at each new SD file (about every 40 s). Every CAN1 frame reaches Linux, so it is read here.
# A reading older than this is no reading (BatteryVolt empty), as for the other CAN values.
BATTERY_FRESH_MS = 5000
# Distance comes from the GNSS speed while a fix is fresh (10 Hz, so at most ~100 ms old). When the newest fix is older
# than this, or there is none (tunnels: 17 minutes on 2026-12-09), it keeps counting on the vehicle speed from CAN (SP-26-3).
DISTANCE_FILL_MS = 250

def battery_frame(can_id, extended, raw):
    """Volts from an ECU answer to 01 42, or None for any other frame."""
    if can_id != 0x7E8 or extended or len(raw) < 5 or raw[0] != 4 or raw[1] != 0x41 or raw[2] != 0x42:
        return None
    return (raw[3] << 8 | raw[4]) / 1000

def obd_label(obd):
    """CAN1 in the status line: listen-only, or asking the ECU over OBD (SP-11, SPEC.md G-5)."""
    if not obd:return '（受信専用）'
    state,sent,rejected,snapshots=(list(obd)+[0,0,0,0])[:4]
    if state==1:return f'（OBD読み出し中 送信{sent}・一括{snapshots}回）'+(f' 拒否{rejected}' if rejected else '')
    if state==2:return '（送信エラーで受信専用に戻した）'
    return '（受信専用・OBD待ち）'

def imu_label(status):
    """The IMU line of the status. imu_resets (firmware SP-35, 2026-12-10): times the STM32 found the BNO055 reading all 0 (it reset
    itself and went back to CONFIG mode) and set it up again since it started; G was 0 for up to a second each time."""
    if not status.get('imu_address'):return '未検出'
    n=status.get('imu_resets') or 0
    return f'正常（設定し直し {n}回）' if n else '正常'

class HardwareDecoder:
    def __init__(self, mount=None):
        # LongAccel/LatAccel/VertAccel are the car's axes from the mounting calibration
        # (imu_mount.py), not BNO055's linear acceleration, which stays in imu_raw.
        self.mount=mount if mount is not None else ImuMount()
        self.distance=0.0
        self.last_itow=None
        self.fill_at=None    # mcu_ms up to which Distance has been counted on the vehicle speed (None: not filling)
        self.seen_itow=None
        self.gnss_hz=None
        self.gnss_intervals=deque(maxlen=20)
        self.can_values={}
        self.can_states={}
        self.last_ms=None
        self.last_can=[]
        self.pvt=None        # the receiver solution in effect: {'at','gps','utc','itow','fix','hacc'}
        self.gps_base=None   # (UTC Unix seconds at the GPS week's start, iTOW) from the last fully resolved NAV-PVT (gnss_clock.py)
        self.battery=None    # (mcu_ms, volts) of the ECU's last answer to 01 42

    def apply_pvt(self, nav, at):
        """One UBX NAV-PVT payload (92 bytes) seen at MCU time `at`, in arrival order."""
        itow=struct.unpack_from('<I',nav)[0]
        if self.seen_itow is not None:
            dt=(itow-self.seen_itow)%604800000
            if dt and dt<=1000:
                # The status-only path may skip a receiver solution. A single
                # 200 ms host gap must not relabel a 100 ms receiver as 5 Hz.
                self.gnss_intervals.append(dt)
                self.gnss_hz=1000/min(self.gnss_intervals)
        self.seen_itow=itow
        gps={'GPSFix':nav[20],'GPSSats':nav[23],'GNSSHz':self.gnss_hz}
        utc=None
        if nav[11]&3==3:utc=pvt_utc_second(nav,itow)
        fix=nav[20]>=3 and bool(nav[21]&1)
        if fix:
            gps.update(Lon=struct.unpack_from('<i',nav,24)[0]*1e-7,Lat=struct.unpack_from('<i',nav,28)[0]*1e-7,Altitude=struct.unpack_from('<i',nav,36)[0]/1000,GPSSpeed=struct.unpack_from('<i',nav,60)[0]*.0036,Yaw=struct.unpack_from('<i',nav,64)[0]*1e-5)
            if self.last_itow is not None:
                dt=(itow-self.last_itow)%604800000
                if 0<dt<=1000:self.distance+=gps['GPSSpeed']*dt/3600000
            self.last_itow=itow
            gps['Distance']=self.distance
        else:self.last_itow=None
        self.mount.on_pvt(nav)
        self.gps_base=gps_base(nav) or self.gps_base
        self.pvt={'at':at,'gps':gps,'utc':utc,'itow':itow,'fix':fix,'hacc':struct.unpack_from('<I',nav,40)[0]/1000 if fix else None}

    def fill_distance(self, stamp, speed):
        """Count Distance on the vehicle speed for the row at `stamp` when there is no fresh fix. True if it did.
        Filling starts from the last fix (the GNSS speed counts only the time up to each solution), and a filled stretch
        is not counted again by the GNSS speed when solutions come back (last_itow is dropped)."""
        pvt=self.pvt
        fresh=pvt is not None and pvt['fix'] and (stamp-pvt['at'])%2**32<=DISTANCE_FILL_MS
        if fresh or not isinstance(speed,(int,float)) or not math.isfinite(speed) or speed<0:
            self.fill_at=None
            return False
        if self.fill_at is None and pvt is not None and pvt['fix']:self.fill_at=pvt['at']
        if self.fill_at is not None:
            dt=(stamp-self.fill_at)%2**32
            if 0<dt<=1000:self.distance+=speed*dt/3600000
        self.fill_at=stamp;self.last_itow=None
        return True

    def lose_pvt(self):
        """No solution within 1 s: GNSS columns go empty and distance/forward learning stop accumulating."""
        if self.pvt is not None or self.last_itow is not None:self.mount.on_pvt(None)
        self.pvt=None;self.last_itow=None

    def decode(self, status, batch, config):
        if self.last_ms is not None and status['mcu_ms'] < self.last_ms:
            self.can_values.clear();self.can_states.clear();self.distance=0;self.last_itow=None;self.fill_at=None
            self.seen_itow=None;self.gnss_hz=None;self.gnss_intervals.clear();self.pvt=None;self.battery=None
            self.mount.restart()
        self.last_ms=status['mcu_ms']
        self.last_can=batch.get('can',[])
        self.feed_can(self.last_can,config)
        legacy='nav' in status
        if legacy:
            # Firmware before 2026-11-09 hands over only the latest solution, in the
            # status snapshot (read at most every 0.1 s, so about 6 of 10 per second).
            nav=bytes.fromhex(status['nav'])
            if len(nav)==92 and status['gnss_at'] and (status['mcu_ms']-status['gnss_at'])%2**32<1000:self.apply_pvt(nav,status['gnss_at'])
            else:self.lose_pvt()
        samples=[]
        for seq,stamp,data in batch.get('rows',[]):
            raw=bytes.fromhex(data)
            if len(raw)==92:
                # Firmware from 2026-11-09 puts every NAV-PVT into the rows, between the IMU rows
                # in the order it arrived, stamped with the MCU time it arrived.
                self.apply_pvt(raw,stamp);continue
            if not legacy and self.pvt is not None and 1000<=(stamp-self.pvt['at'])%2**32<2**31:self.lose_pvt()
            pvt=self.pvt or {'gps':{},'utc':None,'itow':None,'fix':False,'hacc':None}
            gps,gnss_utc,itow=pvt['gps'],pvt['utc'],pvt['itow']
            if len(raw) not in (0,46):raise ValueError('Invalid BNO055 snapshot')
            imu_ok=len(raw)==46
            if not imu_ok:raw=bytes(46)
            x=struct.unpack('<22h',raw[:44]);v=dict.fromkeys(CHANNELS)
            v.update(gps)
            decoded,can_states=self.can_snapshot(stamp,config)
            if self.fill_distance(stamp,decoded.get('Speed')):v['Distance']=self.distance
            if imu_ok:
                for i,name in enumerate(('AccelX','AccelY','AccelZ')):v[name]=x[i]/100
                for i,name in enumerate(('GyroX','GyroY','GyroZ')):v[name]=x[6+i]/16
                v.update(Roll=x[10]/16,Pitch=x[11]/16)
                # Standstill is judged on the vehicle speed when CAN has it, else GNSS.
                speed=decoded.get('Speed') if isinstance(decoded.get('Speed'),(int,float)) else gps.get('GPSSpeed')
                car=self.mount.add([x[0]/100,x[1]/100,x[2]/100],[x[6]/16,x[7]/16,x[8]/16],speed,stamp)
                if car:v.update(LongAccel=car[0],LatAccel=car[1],VertAccel=car[2])
            for name,value in decoded.items():
                if name in v:v[name]=value
            if self.battery is not None and (stamp-self.battery[0])%2**32<=BATTERY_FRESH_MS:v['BatteryVolt']=self.battery[1]
            samples.append({'schema':1,'source':'logger-v2-hardware','demo':False,'seq':seq,'mcu_ms':stamp,'values':v,'can_signals':decoded,'can_states':can_states,'gnss_utc':gnss_utc,'gnss_itow_ms':itow,'imu_raw':data,'imu_calibration':({'system':raw[45]>>6,'gyro':raw[45]>>4&3,'accel':raw[45]>>2&3,'mag':raw[45]&3} if imu_ok else None),'imu_temperature_C':(raw[44] if raw[44]<128 else raw[44]-256) if imu_ok else None,'quaternion':[q/16384 for q in x[12:16]] if imu_ok else None,'gnss_hacc_m':pvt['hacc'],'imu_mount':self.mount.state()})
        if not legacy and self.pvt is not None and 1000<=(status['mcu_ms']-self.pvt['at'])%2**32<2**31:self.lose_pvt()  # the status may be older than the rows
        fix=self.pvt is not None and self.pvt['fix']
        return samples,{'imu':imu_label(status),'gnss':'測位中' if fix else '測位待ち' if self.pvt is not None else '未受信','can':f"CAN1 {status['can_counts'][0]} フレーム{obd_label(status.get('obd'))} / CAN2 センサーハブ {status['can_counts'][1]} フレーム",'sd':'未検出' if not status['sd_ready'] else '記録欠落あり' if status.get('sd_queue_dropped') else 'FAT32を認識できません' if status.get('sd_mounted') is False or status.get('sd_mounted')==0 else f"記録中 EL{status.get('sd_file',0):06}.BIN" if status.get('sd_logging') else '保存エラー' if status.get('sd_errors') else '認識済み' if status['sd_ready'] else '未検出','lte':'電源OFF / SIM・アンテナ未接続'}  # 'camera' is added by server.py from the recording (SP-33)

    def feed_can(self, frames, config):
        """Keep the last 1.5 s of each configured signal from [stamp,channel,id,extended,rtr,hex] frames."""
        for stamp,channel,can_id,extended,rtr,data in frames:
            if rtr:continue
            raw=bytes.fromhex(data)
            if channel==1:
                volts=battery_frame(can_id,extended,raw)
                if volts is not None:self.battery=(stamp,volts)
            for sig in config.signals:
                if sig.channel!=channel or sig.can_id!=can_id or sig.extended!=bool(extended):continue
                if sig.conversion in STATE_LABELS:
                    if sig.conversion == 'sensorhub_oiltemp':value, code = oiltemp_packet(raw)
                    elif sig.conversion == 'brake_press':
                        value, code = brake_packet(raw)
                        if value is not None:value = value*sig.scale+sig.offset
                    elif sig.conversion == 'defi_press':
                        value, code = defivolt_packet(raw, 0)
                        if code == 0 and value < DEFI_PRESS_ADC_LOW:code = 1
                        value = value*sig.scale+sig.offset if code == 0 else None
                    else:
                        value, code = defivolt_packet(raw, sig.byte_offset)
                        if value is not None:value = value*sig.scale+sig.offset
                    for table, item in ((self.can_values,value),(self.can_states,code)):
                        history = table.setdefault(sig.name,deque())
                        history.append((stamp,item))
                        while history and (stamp-history[0][0])%2**32>1500:history.popleft()
                    continue
                width=int(sig.data_type.lstrip('uint'))//8
                if len(raw)<sig.byte_offset+width:continue
                value=int.from_bytes(raw[sig.byte_offset:sig.byte_offset+width],sig.endian,signed=sig.data_type.startswith('int'))
                value=int(bool(value&sig.bit_mask)) if sig.bit_mask else value*sig.scale+sig.offset
                if sig.conversion=='ntc':
                    value=sig.ntc_celsius(value)
                    if value is None:continue
                if math.isfinite(value):
                    history=self.can_values.setdefault(sig.name,deque())
                    history.append((stamp,value))
                    while history and (stamp-history[0][0])%2**32>1500:history.popleft()

    def can_snapshot(self, stamp, config):
        """Signal values fresh within 1 s of stamp, plus State (and Open for oil temperature) for PIC packets."""
        decoded={name:next((value for at,value in reversed(history) if (stamp-at)%2**32<=1000),None) for name,history in self.can_values.items()}
        can_states={}
        for sig in config.signals:
            if sig.conversion not in STATE_LABELS:continue
            code=next((value for at,value in reversed(self.can_states.get(sig.name,())) if (stamp-at)%2**32<=1000),4)
            can_states[sig.name]={'code':code,'label':STATE_LABELS[sig.conversion][code]}
            decoded.setdefault(sig.name,None)
            # A voltage near a rail is still a measured voltage; an oil temperature is not. A brake
            # pressure above the sensor's range is held at the top (brake_packet) and keeps its value.
            if code >= (3 if sig.conversion == 'defi_volt' else 1) and not (sig.conversion == 'brake_press' and code == 2):
                decoded[sig.name]=None
            decoded[sig.name+'State']=code
            if sig.conversion == 'sensorhub_oiltemp':
                decoded[sig.name+'Open']=int(code==1) if code in (0,1,2) else None
        return decoded,can_states
