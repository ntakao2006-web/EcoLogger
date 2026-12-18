import unittest,struct,tempfile,json
from pathlib import Path
from hardware import HardwareDecoder,imu_label,obd_label,unpack_take
from models import Configuration,Signal,validate_sample
from sd_storage import SDStorage
class HardwareTests(unittest.TestCase):
 def test_unpack_take_matches_the_json_form(self):
  # logger_impl.h take() since SP-21: [1][rows length u16][rows][CAN frames], little-endian.
  imu=bytes(range(46));nav=bytes(92)
  rows=struct.pack('<IIB',7,1000,46)+imu+struct.pack('<IIB',8,1003,0)+struct.pack('<IIB',8,1005,92)+nav
  can=struct.pack('<IIBB',1004,0x201,1,8)+bytes(range(8))+struct.pack('<IIBB',1006,0x18FEF100,2|4,3)+b''+struct.pack('<IIBB',1007,0x7df,1|8,0)
  raw=bytes([1,len(rows)&255,len(rows)>>8])+rows+can
  self.assertEqual(unpack_take(raw),{'rows':[[7,1000,imu.hex()],[8,1003,''],[8,1005,nav.hex()]],
   'can':[[1004,1,0x201,0,0,'0001020304050607'],[1006,2,0x18FEF100,1,0,'010203'],[1007,1,0x7df,0,1,'']]})
  self.assertEqual(unpack_take(bytes([1,0,0])),{'rows':[],'can':[]})
 def test_unpack_take_refuses_broken_answers(self):
  for raw in (b'',bytes([2,0,0]),bytes([1,9,0])+bytes(8),bytes([1,0,0])+struct.pack('<IIBB',1,2,1,9)+bytes(9),bytes([1,0,0])+struct.pack('<IIBB',1,2,1,8)+bytes(7)):
   with self.assertRaises(ValueError):unpack_take(raw)
 def test_obd_label(self):
  # SP-11: older firmware has no "obd" in its status; state 0 waits, 1 asks the ECU, 2 went back to listen-only.
  self.assertEqual(obd_label(None),'（受信専用）')
  self.assertEqual(obd_label([0,0,0,0]),'（受信専用・OBD待ち）')
  self.assertEqual(obd_label([1,120,0,2]),'（OBD読み出し中 送信120・一括2回）')
  self.assertEqual(obd_label([2,5,0,1]),'（送信エラーで受信専用に戻した）')
 def test_battery_volt_from_obd_answer(self):
  # 2026-12-03: the ECU's answer to 01 42 on CAN1 (0x7E8 04 41 42 35 7E = 13.694 V, NCEC 2026-12-03) fills
  # BatteryVolt for 5 s; other 0x7E8 answers, CAN2, extended ids and multi-frame pieces do not.
  cfg=Configuration(signals=[])
  def sample(decoder,frames,stamp):
   state=self.state();state['mcu_ms']=stamp
   return decoder.decode(state,{'rows':[[1,stamp,'']],'can':[list(f) for f in frames]},cfg)[0][0]['values']['BatteryVolt']
  d=HardwareDecoder()
  self.assertIsNone(sample(d,[],1000))
  self.assertAlmostEqual(sample(d,[(1000,1,0x7e8,0,0,'044142357e000000')],1010),13.694)
  self.assertAlmostEqual(sample(d,[(1100,1,0x7e8,0,0,'0441100355000000'),(1200,2,0x7e8,0,0,'0441420fa0000000'),(1300,1,0x7e8,1,0,'0441420fa0000000'),(1400,1,0x7e8,0,0,'1006414200000000')],5990),13.694)
  self.assertIsNone(sample(d,[],6020))
  self.assertAlmostEqual(sample(d,[(6100,1,0x7e8,0,0,'04414235d6000000')],6110),13.782)
  self.assertIsNone(sample(d,[],50))  # the MCU restarted
 def oil_config(self):
  return Configuration(signals=[Signal(name='OilTemp',unit='°C',channel=2,can_id=0x600,byte_offset=0,data_type='int16',scale=.01,conversion='sensorhub_oiltemp')])
 def oil_sample(self,decoder,packets,stamp=2000):
  batch={'rows':[[1,stamp,'']],'can':[[at,2,0x600,0,0,data] for at,data in packets]}
  state=self.state();state['mcu_ms']=stamp
  return decoder.decode(state,batch,self.oil_config())[0][0]
 def test_pic_oiltemp_open_invalidates_prior_temperature_and_recovers(self):
  decoder=HardwareDecoder();valid=struct.pack('<hHI',2365,2065,10172).hex();opened=struct.pack('<hHI',-32768,4094,0xffffffff).hex()
  sample=self.oil_sample(decoder,[(1990,valid),(2010,opened)],2000)
  self.assertAlmostEqual(sample['can_signals']['OilTemp'],23.65)
  sample=self.oil_sample(decoder,[],2020)
  self.assertIsNone(sample['can_signals']['OilTemp']);self.assertEqual(sample['can_signals']['OilTempOpen'],1)
  self.assertEqual(sample['can_states']['OilTemp'],{'code':1,'label':'オープン'})
  sample=self.oil_sample(decoder,[(2030,valid)],2040)
  self.assertAlmostEqual(sample['can_signals']['OilTemp'],23.65);self.assertEqual(sample['can_signals']['OilTempState'],0)
 def test_pic_oiltemp_short_bad_frame_timeout_and_mcu_reset(self):
  decoder=HardwareDecoder()
  sample=self.oil_sample(decoder,[(1990,struct.pack('<hHI',-32768,0,0).hex())])
  self.assertEqual(sample['can_states']['OilTemp']['code'],2);self.assertIsNone(sample['can_signals']['OilTemp'])
  for payload in ('0080',struct.pack('<hHI',-32768,2048,0xffffffff).hex(),struct.pack('<hHI',2500,4095,10000).hex()):
   sample=self.oil_sample(decoder,[(2010,payload)],2020)
   self.assertEqual(sample['can_states']['OilTemp']['code'],3);self.assertIsNone(sample['can_signals']['OilTemp'])
  sample=self.oil_sample(decoder,[],3020)
  self.assertEqual(sample['can_states']['OilTemp']['code'],4);self.assertIsNone(sample['can_signals']['OilTempOpen'])
  sample=self.oil_sample(decoder,[],10)
  self.assertEqual(sample['can_states']['OilTemp']['code'],4)
 def test_pic_oiltemp_layout_and_channel_name_validation(self):
  oil=self.oil_config().signals[0]
  for bad in ({'channel':1},{'scale':1},{'data_type':'uint16'},{'byte_offset':1},{'endian':'big'}):
   with self.assertRaises(ValueError):Signal(**{**oil.model_dump(),**bad})
  with self.assertRaises(ValueError):Configuration(signals=[oil,Signal(name='OilTempOpen',can_id=0x123)])
 def defi_config(self):
  return Configuration(signals=[Signal(name=name,unit='V',channel=2,can_id=0x580,byte_offset=at,data_type='uint16',scale=5/4095,conversion='defi_volt') for name,at in (('PressVolt',0),('Temp1Volt',2),('Temp2Volt',4))])
 def defi_frame(self,press,temp1,temp2,flags=None,version=1):
  if flags is None:flags=sum(1<<i for i,adc in enumerate((press,temp1,temp2)) if adc<=4)|sum(1<<3+i for i,adc in enumerate((press,temp1,temp2)) if adc>=4091)
  return struct.pack('<3HBB',press,temp1,temp2,flags,version).hex()
 def defi_sample(self,decoder,frames,stamp=2000):
  # frames: (mcu_ms, channel, id, extended, rtr, hex)
  batch={'rows':[[1,stamp,'']],'can':[list(f) for f in frames]}
  state=self.state();state['mcu_ms']=stamp
  return decoder.decode(state,batch,self.defi_config())[0][0]
 def test_defi_voltage_packet_from_handoff_example(self):
  # lintaroh_answer_20261101_defi_volt.md: PRESS=0, TEMP1=2048, TEMP2=4095 -> 00 00 00 08 FF 0F 21 01
  self.assertEqual(self.defi_frame(0,2048,4095),'00000008ff0f2101')
  s=self.defi_sample(HardwareDecoder(),[(1990,2,0x580,0,0,'00000008ff0f2101')])
  self.assertEqual(s['can_signals']['PressVolt'],0);self.assertAlmostEqual(s['can_signals']['Temp1Volt'],2.501,places=3);self.assertAlmostEqual(s['can_signals']['Temp2Volt'],5)
  self.assertEqual({k:v['label'] for k,v in s['can_states'].items()},{'PressVolt':'下限付近','Temp1Volt':'未校正','Temp2Volt':'上限付近'})
  self.assertEqual([s['can_signals'][n+'State'] for n in ('PressVolt','Temp1Volt','Temp2Volt')],[1,0,2])
  self.assertNotIn('PressVoltOpen',s['can_signals'])  # a rail flag never proves an open/short
 def test_defi_voltage_rail_boundaries(self):
  for adc,code in ((4,1),(5,0),(4090,0),(4091,2)):
   s=self.defi_sample(HardwareDecoder(),[(1990,2,0x580,0,0,self.defi_frame(adc,2048,2048))])
   self.assertEqual(s['can_states']['PressVolt']['code'],code,adc);self.assertAlmostEqual(s['can_signals']['PressVolt'],adc*5/4095)
 def test_defi_voltage_bad_frames_never_keep_the_previous_value(self):
  good=self.defi_frame(1000,2000,3000)
  bad=[good[:14],good+'00',self.defi_frame(1000,2000,3000,version=2),self.defi_frame(1000,2000,3000,version=0),
   struct.pack('<3HBB',4096,2000,3000,0,1).hex(),struct.pack('<3HBB',1000,2000,3000,0x40,1).hex(),struct.pack('<3HBB',1000,2000,3000,0x80,1).hex(),
   struct.pack('<3HBB',1000,2000,3000,0x01,1).hex(),struct.pack('<3HBB',4,2000,3000,0,1).hex(),struct.pack('<3HBB',1000,2000,4095,0,1).hex(),
   struct.pack('<3HBB',1000,2000,3000,0x08,1).hex()]
  for payload in bad:
   decoder=HardwareDecoder();self.defi_sample(decoder,[(1980,2,0x580,0,0,good)],1985)
   s=self.defi_sample(decoder,[(1990,2,0x580,0,0,payload)])
   self.assertEqual({v['code'] for v in s['can_states'].values()},{3},payload)
   self.assertEqual([s['can_signals'][n] for n in ('PressVolt','Temp1Volt','Temp2Volt')],[None]*3,payload)
  s=self.defi_sample(decoder,[(2010,2,0x580,0,0,good)],2020)
  self.assertAlmostEqual(s['can_signals']['Temp2Volt'],3000*5/4095);self.assertEqual(s['can_states']['Temp2Volt']['code'],0)
 def test_defi_voltage_ignores_rtr_extended_id_and_can1(self):
  for frame in ((1990,2,0x580,0,1,''),(1990,2,0x580,1,0,self.defi_frame(1000,2000,3000)),(1990,1,0x580,0,0,self.defi_frame(1000,2000,3000))):
   s=self.defi_sample(HardwareDecoder(),[frame])
   self.assertEqual(s['can_states']['PressVolt'],{'code':4,'label':'通信途絶'},frame);self.assertIsNone(s['can_signals']['PressVolt'])
 def test_defi_voltage_timeout_and_mcu_reset(self):
  decoder=HardwareDecoder();good=self.defi_frame(1000,2000,3000)
  s=self.defi_sample(decoder,[(1990,2,0x580,0,0,good)],2990);self.assertEqual(s['can_states']['PressVolt']['code'],0)  # 1.0 s old: still fresh
  s=self.defi_sample(decoder,[],2991);self.assertEqual(s['can_states']['PressVolt']['code'],4);self.assertIsNone(s['can_signals']['PressVolt'])
  self.defi_sample(decoder,[(2995,2,0x580,0,0,good)],3000)
  s=self.defi_sample(decoder,[],10)  # MCU restarted: the frame from before is not current
  self.assertEqual(s['can_signals']['PressVoltState'],4);self.assertIsNone(s['can_signals']['PressVolt'])
 def test_defi_voltage_layout_and_columns(self):
  from models import signal_columns
  sig=self.defi_config().signals[0]
  for bad in ({'channel':1},{'extended':True,'can_id':0x580},{'byte_offset':1},{'byte_offset':6},{'data_type':'int16'},{'endian':'big'},{'scale':0},{'scale':-1}):
   with self.assertRaises(ValueError):Signal(**{**sig.model_dump(),**bad})
  Signal(**{**sig.model_dump(),'scale':1,'unit':''})  # ADC counts are allowed too
  with self.assertRaises(ValueError):Configuration(signals=[sig,Signal(name='PressVoltState',can_id=0x123)])
  self.assertEqual(signal_columns(self.defi_config()),['PressVolt','PressVoltState','Temp1Volt','Temp1VoltState','Temp2Volt','Temp2VoltState'])
  self.assertEqual(Configuration.model_validate_json(self.defi_config().model_dump_json()),self.defi_config())
 def press_config(self):
  # tools/setups/vehicles/ncec.json OilPress: kPa = (ADC - 533.0) * 5/4095 * 250/1.1088, next to the three voltages
  kpa_per_v=250/(5.544/5)
  return Configuration(signals=[*self.defi_config().signals,Signal(name='OilPress',unit='kPa',channel=2,can_id=0x580,byte_offset=0,data_type='uint16',scale=5/4095*kpa_per_v,offset=-533.0*5/4095*kpa_per_v,conversion='defi_press')])
 def press_sample(self,decoder,frames,stamp=2000):
  batch={'rows':[[1,stamp,'']],'can':[list(f) for f in frames]}
  state=self.state();state['mcu_ms']=stamp
  return decoder.decode(state,batch,self.press_config())[0][0]
 def test_defi_oil_pressure_from_press(self):
  # key on, engine off 0.651 V = 0 kPa; a hot idle read 1.579 V and 3000 rpm 2.772 V (2026-12-18/19)
  for volts,kpa in ((0.6508,0),(1.579,209.3),(2.772,478.3)):
   s=self.press_sample(HardwareDecoder(),[(1990,2,0x580,0,0,self.defi_frame(round(volts*4095/5),2000,2000))])
   self.assertEqual(s['can_states']['OilPress'],{'code':0,'label':'正常'})
   self.assertAlmostEqual(s['can_signals']['OilPress'],kpa,delta=0.3)
   self.assertEqual(s['can_signals']['OilPressState'],0)
   self.assertAlmostEqual(s['can_signals']['PressVolt'],round(volts*4095/5)*5/4095)  # the voltage is still logged beside it
 def test_defi_oil_pressure_without_supply_or_at_the_rail_is_empty(self):
  # the Defi unit is off with the key: 0 V, and on the way down at key-off every voltage in between
  for adc,code in ((0,1),(4,1),(5,1),(200,1),(368,1),(369,0),(4090,0),(4091,2),(4095,2)):
   s=self.press_sample(HardwareDecoder(),[(1990,2,0x580,0,0,self.defi_frame(adc,2000,2000))])
   self.assertEqual(s['can_states']['OilPress']['code'],code,adc);self.assertEqual(s['can_signals']['OilPressState'],code,adc)
   if code:self.assertIsNone(s['can_signals']['OilPress'],adc)  # never -147 kPa for an unpowered sensor
   else:self.assertIsNotNone(s['can_signals']['OilPress'],adc)
   self.assertIsNotNone(s['can_signals']['PressVolt'],adc)  # a voltage near a rail is still a voltage
 def test_defi_oil_pressure_bad_frames_and_timeout(self):
  good=self.defi_frame(1500,2000,2000)
  for payload in (good[:14],self.defi_frame(1500,2000,2000,version=2),self.defi_frame(1500,2000,2000,flags=1),self.defi_frame(1500,4,2000,flags=0)):
   decoder=HardwareDecoder();self.press_sample(decoder,[(1980,2,0x580,0,0,good)],1985)
   s=self.press_sample(decoder,[(1990,2,0x580,0,0,payload)])
   self.assertEqual(s['can_states']['OilPress']['code'],3,payload);self.assertIsNone(s['can_signals']['OilPress'],payload)
  decoder=HardwareDecoder()
  s=self.press_sample(decoder,[(1990,2,0x580,0,0,good)],2990);self.assertEqual(s['can_states']['OilPress']['code'],0)
  s=self.press_sample(decoder,[],2991);self.assertEqual(s['can_states']['OilPress'],{'code':4,'label':'通信途絶'});self.assertIsNone(s['can_signals']['OilPress'])
 def test_defi_oil_pressure_layout_and_columns(self):
  from models import signal_columns
  sig=self.press_config().signals[-1]
  for bad in ({'channel':1},{'extended':True},{'byte_offset':2},{'data_type':'int16'},{'endian':'big'},{'scale':0},{'bit_mask':1}):
   with self.assertRaises(ValueError):Signal(**{**sig.model_dump(),**bad})
  with self.assertRaises(ValueError):Configuration(signals=[sig,Signal(name='OilPressState',can_id=0x123)])
  self.assertEqual(signal_columns(self.press_config())[-2:],['OilPress','OilPressState'])
  self.assertEqual(Configuration.model_validate_json(self.press_config().model_dump_json()),self.press_config())
 def brake_config(self):
  # tools/setups/vehicles/ncec.json BrakePress: bar = (ADC*5/4095/1.1088 - 0.5) * 500 * 0.0689475729 (the PIC reads 1.1088 times high)
  bar_per_v=500*0.0689475729/1.1088
  return Configuration(signals=[Signal(name='BrakePress',unit='bar',channel=2,can_id=0x581,byte_offset=0,data_type='uint16',scale=5/4095*bar_per_v,offset=-0.5*1.1088*bar_per_v,conversion='brake_press')])
 def brake_frame(self,adc,flags=None,seq=7,busy=0,version=1,reserved=(0,0)):
  if flags is None:flags=(adc<=4)|(adc>=4091)<<1
  return struct.pack('<HBBBBBB',adc,flags,seq,busy,*reserved,version).hex()
 def brake_sample(self,decoder,frames,stamp=2000):
  batch={'rows':[[1,stamp,'']],'can':[list(f) for f in frames]}
  state=self.state();state['mcu_ms']=stamp
  return decoder.decode(state,batch,self.brake_config())[0][0]
 def test_brake_pressure_from_the_pic_v9_frame(self):
  # at the sensor 0.5 V is 0 bar, 4.5 V is 2000 psi = 137.9 bar, 1.5 V is 500 psi = 34.47 bar; the PIC reads them 1.1088 times high
  for volts,bar in ((0.5,0),(1.5,34.474),(4.5,137.895)):
   adc=round(volts*1.1088*4095/5)
   s=self.brake_sample(HardwareDecoder(),[(1990,2,0x581,0,0,self.brake_frame(adc))])
   self.assertEqual(s['can_states']['BrakePress'],{'code':0,'label':'正常'})
   self.assertAlmostEqual(s['can_signals']['BrakePress'],bar,delta=0.05)
   self.assertEqual(s['can_signals']['BrakePressState'],0)
 def test_brake_pressure_without_supply_or_shorted_high_is_empty(self):
  per_v=500*0.0689475729/1.1088;top=4086*5/4095*per_v-0.5*1.1088*per_v
  self.assertAlmostEqual(top,137.9,delta=0.1)  # 2000 psi, the top of the sensor (and of the video gauge)
  # until 2026-12-19 the top was ADC 3767 (126 bar) and the rail was empty; the sensor's top sits next to the rail
  for adc,code,bar in ((0,1,None),(368,1,None),(369,0,'v'),(3767,0,'v'),(4086,0,top),(4087,2,top),(4090,2,top),(4091,2,top),(4095,2,top)):
   s=self.brake_sample(HardwareDecoder(),[(1990,2,0x581,0,0,self.brake_frame(adc))])
   self.assertEqual(s['can_states']['BrakePress']['code'],code,adc)
   self.assertEqual(s['can_signals']['BrakePressState'],code,adc)
   if bar is None:self.assertIsNone(s['can_signals']['BrakePress'],adc)  # never -17 bar for an unpowered sensor
   elif bar=='v':self.assertIsNotNone(s['can_signals']['BrakePress'],adc)
   else:self.assertAlmostEqual(s['can_signals']['BrakePress'],bar,places=9,msg=adc)  # above the range: held at the top
 def test_brake_pressure_bad_frames_never_keep_the_previous_value(self):
  good=self.brake_frame(1000)
  bad=[good[:14],good+'00',self.brake_frame(1000,version=2),self.brake_frame(1000,version=0),self.brake_frame(1000,flags=1),
   self.brake_frame(1000,flags=4),self.brake_frame(4,flags=0),self.brake_frame(4095,flags=0),self.brake_frame(1000,reserved=(1,0)),
   self.brake_frame(1000,reserved=(0,1)),struct.pack('<HBBBBBB',4096,0,0,0,0,0,1).hex()]
  for payload in bad:
   decoder=HardwareDecoder();self.brake_sample(decoder,[(1980,2,0x581,0,0,good)],1985)
   s=self.brake_sample(decoder,[(1990,2,0x581,0,0,payload)])
   self.assertEqual(s['can_states']['BrakePress']['code'],3,payload);self.assertIsNone(s['can_signals']['BrakePress'],payload)
  # the sequence and busy bytes are diagnostics: any value is a good frame
  s=self.brake_sample(HardwareDecoder(),[(1990,2,0x581,0,0,self.brake_frame(1000,seq=255,busy=255))])
  self.assertEqual(s['can_states']['BrakePress']['code'],0)
 def test_brake_pressure_ignores_other_ids_and_times_out(self):
  for frame in ((1990,2,0x580,0,0,self.brake_frame(1000)),(1990,2,0x581,1,0,self.brake_frame(1000)),(1990,1,0x581,0,0,self.brake_frame(1000)),(1990,2,0x581,0,1,'')):
   s=self.brake_sample(HardwareDecoder(),[frame])
   self.assertEqual(s['can_states']['BrakePress'],{'code':4,'label':'通信途絶'},frame);self.assertIsNone(s['can_signals']['BrakePress'])
  decoder=HardwareDecoder()
  s=self.brake_sample(decoder,[(1990,2,0x581,0,0,self.brake_frame(1000))],2990);self.assertEqual(s['can_states']['BrakePress']['code'],0)
  s=self.brake_sample(decoder,[],2991);self.assertEqual(s['can_states']['BrakePress']['code'],4);self.assertIsNone(s['can_signals']['BrakePress'])
 def test_brake_pressure_layout_and_columns(self):
  from models import signal_columns
  sig=self.brake_config().signals[0]
  for bad in ({'channel':1},{'extended':True},{'byte_offset':2},{'data_type':'int16'},{'endian':'big'},{'scale':0},{'bit_mask':1}):
   with self.assertRaises(ValueError):Signal(**{**sig.model_dump(),**bad})
  with self.assertRaises(ValueError):Configuration(signals=[sig,Signal(name='BrakePressState',can_id=0x123)])
  self.assertEqual(signal_columns(self.brake_config()),['BrakePress','BrakePressState'])
  self.assertEqual(Configuration.model_validate_json(self.brake_config().model_dump_json()),self.brake_config())
 def test_gnss_cadence_does_not_halve_when_status_skips_one_solution(self):
  decoder=HardwareDecoder();state=self.state();nav=bytearray(92);nav[20]=3;nav[21]=1
  for itow,expected in [(1000,None),(1100,10),(1300,10),(1500,10)]:
   struct.pack_into('<I',nav,0,itow);state.update(nav=nav.hex(),gnss_at=1900)
   samples,_=decoder.decode(state,self.batch(),Configuration())
   self.assertEqual(samples[0]['values']['GNSSHz'],expected)
 def test_utc_second_matches_the_itow_fraction_when_the_receiver_rounds_up(self):
  # 2026-12-10 in a tunnel: sec 10, nano -1 ms, iTOW ...999. Readers add iTOW's fraction to the second.
  from podium import utc_milliseconds
  from datetime import datetime,timezone
  decoder=HardwareDecoder();state=self.state()
  def utc(itow,sec,nano,minute=34,hour=8,day=10):
   nav=bytearray(92);struct.pack_into('<I',nav,0,itow);struct.pack_into('<H',nav,4,2026);nav[6:11]=bytes([12,day,hour,minute,sec])
   nav[11]=7;struct.pack_into('<i',nav,16,nano);state.update(nav=nav.hex(),gnss_at=1900)
   s=decoder.decode(state,self.batch(),Configuration())[0][0]
   return s['gnss_utc'],utc_milliseconds(s)
  ms=lambda text:int(datetime(2026,12,10,8,34,int(text),tzinfo=timezone.utc).timestamp()*1000)
  self.assertEqual(utc(376467999,10,-1000000),('2026-12-10T08:34:09Z',ms(9)+999))   # was 08:34:10 → 10.999
  self.assertEqual(utc(376467999,10,-600000)[1],ms(9)+999)                          # rounds to the same ms either way
  self.assertEqual(utc(376468000,10,-400),('2026-12-10T08:34:10Z',ms(10)))          # a hair before the second stays
  self.assertEqual(utc(376468100,10,100000000),('2026-12-10T08:34:10Z',ms(10)+100))  # the ordinary 10 Hz solution
  self.assertEqual(utc(376467999,0,-1000000,minute=0,hour=0,day=11)[0],'2026-12-10T23:59:59Z')  # crosses the day
 def pvt(self,itow,lat_e7,fix=3):
  nav=bytearray(92);struct.pack_into('<I',nav,0,itow);nav[20]=fix;nav[21]=1;nav[23]=20
  struct.pack_into('<i',nav,28,lat_e7);struct.pack_into('<i',nav,60,30000);return nav.hex()
 def rows(self,start,count):
  raw=bytearray(46);struct.pack_into('<h',raw,4,981);struct.pack_into('<h',raw,24,16384)
  return [[start//10+i,start+i*10,raw.hex()] for i in range(count)]
 def live(self,mcu_ms):return {'mcu_ms':mcu_ms,'imu_address':40,'sd_ready':1,'can_counts':[0,0]}  # status from 2026-11-09: no nav/gnss_at
 def fix_row(self,at,itow,lat_e7,fix=3):return [0,at,self.pvt(itow,lat_e7,fix)]
 def with_fixes(self,rows,*fixes):return sorted(rows+list(fixes),key=lambda r:r[1])  # the MCU appends both in arrival order
 def test_every_solution_in_the_rows_reaches_the_rows_after_it(self):
  # Firmware from 2026-11-09 puts every NAV-PVT into logger.take's rows as a 92-byte entry.
  decoder=HardwareDecoder()
  batch={'rows':self.with_fixes(self.rows(2000,20),self.fix_row(2005,1000,350000000),self.fix_row(2105,1100,350000100)),'can':[]}
  s,sensors=decoder.decode(self.live(2100),batch,Configuration())   # status older than the last solution
  self.assertEqual(len(s),20)                                         # solutions are not IMU samples
  self.assertEqual([x['gnss_itow_ms'] for x in s[:2]],[None,1000])   # 2000 is before the first solution arrived
  self.assertEqual(s[10]['gnss_itow_ms'],1000);self.assertEqual(s[11]['gnss_itow_ms'],1100)  # 2100 vs 2110
  self.assertAlmostEqual(s[19]['values']['Lat'],35.00001);self.assertEqual(s[19]['values']['GNSSHz'],10)
  self.assertAlmostEqual(s[19]['values']['Distance'],30000*.0036*100/3600000)   # 108 km/h for 100 ms, in km
  self.assertEqual(sensors['gnss'],'測位中')
 def drive(self,config,gap=(2100,5000),end=7000):
  """108 km/h from 1000 ms to `end`: a solution every 100 ms (GNSS speed 108 km/h) except in `gap` (a tunnel),
  CAN Speed 108 km/h every 50 ms (0x201 byte 4, like the NC). One sample per 10 ms, handed over 1 s at a time"""
  fixes=[self.fix_row(at+5,(at-1000),350000000) for at in range(1000,end,100) if not gap[0]<=at<gap[1]]
  can=[[at,1,0x201,0,0,'00000000'+(20800).to_bytes(2,'big').hex()+'0000'] for at in range(990,end,50)]
  decoder=HardwareDecoder();out=[]
  for start in range(1000,end,1000):
   batch={'rows':self.with_fixes(self.rows(start,100),*[f for f in fixes if start<=f[1]<start+1000]),'can':[c for c in can if start-10<=c[0]<start+1000]}
   out+=decoder.decode(self.live(start+990),batch,config)[0]
  return {x['mcu_ms']:x['values']['Distance'] for x in out}
 def speed_config(self):
  return Configuration(signals=[Signal(name='Speed',unit='km/h',channel=1,can_id=0x201,byte_offset=4,data_type='uint16',endian='big',scale=.01,offset=-100)])
 def test_distance_counts_on_the_vehicle_speed_while_gnss_is_lost(self):
  # 2026-12-09: 17 minutes without a fix in a tunnel left Distance at 2.2 km where the vehicle speed gives 19.2 km (SP-26-3)
  d=self.drive(self.speed_config())
  self.assertAlmostEqual(d[2050],.03*1.0,delta=.0004)          # 0.03 km/s, counted on the GNSS speed from the first solution (1005)
  self.assertAlmostEqual(d[3500],.03*2.495,delta=.0004)        # no solution since 2005: still counting, on CAN
  self.assertTrue(all(d[t] is not None for t in range(2000,7000,10)))
  self.assertTrue(all(d[t]<=d[t+10] for t in range(1010,6990,10)))
  self.assertAlmostEqual(d[6990],.03*5.9,delta=.0004)          # up to the last solution (6905), as if it had never been lost: the tunnel is not counted twice
 def test_distance_without_vehicle_speed_stops_while_gnss_is_lost(self):
  d=self.drive(Configuration())
  self.assertIsNone(d[3500])                                   # as before: nothing to count on
  self.assertAlmostEqual(d[6990],.03*(1.0+1.9),delta=.0004)    # only the time with solutions (1005-2005 and 5005-6905)
 def test_distance_does_not_mix_sources_while_solutions_keep_coming(self):
  d=self.drive(self.speed_config(),gap=(0,0))
  self.assertAlmostEqual(d[6990],.03*5.9,delta=.0004)          # every solution arrived on time: GNSS only, same as before
 def test_solution_after_the_last_row_carries_into_the_next_take(self):
  decoder=HardwareDecoder()
  s,_=decoder.decode(self.live(2100),{'rows':self.rows(2000,5)+[self.fix_row(2095,1000,350000000)],'can':[]},Configuration())
  self.assertTrue(all(x['gnss_itow_ms'] is None for x in s))
  s,_=decoder.decode(self.live(2200),{'rows':self.rows(2100,5),'can':[]},Configuration())
  self.assertTrue(all(x['gnss_itow_ms']==1000 for x in s))
 def test_solutions_in_the_rows_expire_after_one_second(self):
  decoder=HardwareDecoder()
  s,sensors=decoder.decode(self.live(3500),{'rows':[self.fix_row(1990,1000,350000000)]+self.rows(2000,2)+self.rows(3100,2),'can':[]},Configuration())
  self.assertEqual(s[0]['values']['Lat'],35);self.assertIsNone(s[2]['values']['Lat']);self.assertIsNone(s[2]['gnss_itow_ms'])
  self.assertEqual(sensors['gnss'],'未受信')
 def test_solution_without_fix_is_received_but_not_positioned(self):
  decoder=HardwareDecoder()
  s,sensors=decoder.decode(self.live(2010),{'rows':[self.fix_row(1990,1000,0,fix=0)]+self.rows(2000,1),'can':[]},Configuration())
  self.assertIsNone(s[0]['values']['Lat']);self.assertEqual(s[0]['values']['GPSFix'],0);self.assertEqual(sensors['gnss'],'測位待ち')
 def state(self):return {'mcu_ms':2000,'gnss_at':0,'nav':'00'*92,'imu_address':40,'sd_ready':1,'can_counts':[0,0]}
 def batch(self):
  raw=bytearray(46);struct.pack_into('<h',raw,4,981);struct.pack_into('<h',raw,24,16384)
  return {'rows':[[1,2000,raw.hex()]],'can':[]}
 def test_absent_gps_vehicle_channels_and_finite_imu(self):
  samples,sensors=HardwareDecoder().decode(self.state(),self.batch(),Configuration())
  s=validate_sample(samples[0]);self.assertIsNone(s['values']['RPM']);self.assertIsNone(s['values']['Lat']);self.assertAlmostEqual(s['values']['AccelZ'],9.81);self.assertEqual(s['quaternion'],[1,0,0,0])
  self.assertNotIn('camera',sensors)  # SP-33: the decoder cannot see the camera; server.py adds it from the recording
 def test_imu_label_tells_when_it_was_set_up_again(self):
  # SP-35: the firmware sets a BNO055 that went back to CONFIG mode up again and counts it
  self.assertEqual(imu_label(self.state()),'正常')                        # a firmware before SP-35 sends no imu_resets
  self.assertEqual(imu_label({**self.state(),'imu_resets':0}),'正常')
  self.assertEqual(imu_label({**self.state(),'imu_resets':2}),'正常（設定し直し 2回）')
  self.assertEqual(imu_label({**self.state(),'imu_address':0,'imu_resets':2}),'未検出')
  _,sensors=HardwareDecoder().decode({**self.state(),'imu_resets':1},self.batch(),Configuration())
  self.assertEqual(sensors['imu'],'正常（設定し直し 1回）')
 def test_missing_imu_keeps_real_time_and_gnss(self):
  state=self.state();state['imu_address']=0
  samples,_=HardwareDecoder().decode(state,{'rows':[[1,2000,'']],'can':[]},Configuration())
  self.assertEqual(samples[0]['mcu_ms'],2000);self.assertIsNone(samples[0]['values']['AccelZ']);self.assertIsNone(samples[0]['quaternion'])
 def test_fix_validity_and_expiration(self):
  state=self.state();nav=bytearray(92);nav[20]=3;nav[21]=1;nav[23]=19;struct.pack_into('<i',nav,28,350000000);state.update(nav=nav.hex(),gnss_at=1900)
  decoder=HardwareDecoder();s,_=decoder.decode(state,self.batch(),Configuration());self.assertEqual(s[0]['values']['Lat'],35)
  state['mcu_ms']=4000;s,_=decoder.decode(state,self.batch(),Configuration());self.assertIsNone(s[0]['values']['Lat'])
 def test_signed_extended_can_and_expiration(self):
  config=Configuration(signals=[Signal(name='RPM',channel=2,can_id=0x1234,extended=True,byte_offset=0,data_type='int16',scale=.25)])
  batch=self.batch();batch['can']=[[1990,2,0x1234,1,0,'fcff']]
  decoder=HardwareDecoder();s,_=decoder.decode(self.state(),batch,config);self.assertEqual(s[0]['values']['RPM'],-1)
  batch['can']=[];batch['rows'][0][1]=4000;s,_=decoder.decode(self.state(),batch,config);self.assertIsNone(s[0]['values']['RPM'])
 def test_sensor_hub_ntc_oil_temperature(self):
  # 10 kΩ pull-up, beta-like sensor: 25 °C = 10 kΩ, 85 °C = 1.1 kΩ.
  oil=Signal(name='OilTemp',unit='°C',channel=2,can_id=0x500,byte_offset=2,data_type='uint16',scale=1/65535,conversion='ntc',pullup_ohm=10000,ntc_points=[(85,1100),(25,10000)])
  self.assertAlmostEqual(oil.ntc_celsius(.5),25,places=6)            # R = 10 kΩ
  self.assertAlmostEqual(oil.ntc_celsius(1100/11100),85,places=6)    # R = 1.1 kΩ
  self.assertTrue(25<oil.ntc_celsius(.3)<85);self.assertLess(oil.ntc_celsius(.7),25)  # between / colder (extrapolated)
  self.assertIsNone(oil.ntc_celsius(0));self.assertIsNone(oil.ntc_celsius(1))      # shorted / open
  # 2026-12-18: the key-off ramp of the Defi supply read 173-177 °C; above 160 °C is not a temperature
  self.assertAlmostEqual(oil.ntc_celsius(.02),150,delta=1)   # still a temperature
  self.assertIsNone(oil.ntc_celsius(.01))                      # about 185 °C by the curve: dropped
  frame=bytes([0,0])+int(.5*65535).to_bytes(2,'little')+bytes([7,1])
  batch=self.batch();batch['can']=[[1990,2,0x500,0,0,frame.hex()],[1991,1,0x500,0,0,'00000000']]
  s,_=HardwareDecoder().decode(self.state(),batch,Configuration(signals=[oil]))
  self.assertAlmostEqual(s[0]['can_signals']['OilTemp'],25,places=2)
  batch['can']=[[1990,2,0x500,0,0,(bytes(2)+(65535).to_bytes(2,'little')+bytes(2)).hex()]]
  s,_=HardwareDecoder().decode(self.state(),batch,Configuration(signals=[oil]))
  self.assertIsNone(s[0]['can_signals'].get('OilTemp'))  # open circuit is not a temperature
  for bad in ({'pullup_ohm':None},{'ntc_points':[(25,10000)]},{'ntc_points':[(25,1000),(85,2000)]}):
   with self.assertRaises(ValueError):Signal(**{**oil.model_dump(),**bad})
  self.assertEqual(Configuration.model_validate_json(Configuration(signals=[oil]).model_dump_json()).signals[0],oil)
 def test_sd_copy_real_fat_preserves_existing_file(self):
  from pyfatfs.PyFat import PyFat
  from pyfatfs.PyFatFS import PyFatFS
  with tempfile.TemporaryDirectory() as folder:
   folder=Path(folder);image=folder/'fat.img';image.touch();fat=PyFat();fat.mkfs(str(image),fat_type=32,size=64*1024*1024);fat.close()
   with PyFatFS(str(image)) as fs:fs.writetext('/KEEP.TXT','existing data')
   mbr=bytearray(512);mbr[450]=0x0c;struct.pack_into('<II',mbr,454,2048,image.stat().st_size//512);mbr[510:]=b'\x55\xaa'
   scratch=bytearray(512)
   def call(text):
    if text=='SD':return 'SD ready'
    if text.startswith('H'):
     at,data=text[1:].split(':');data=bytes.fromhex(data);scratch[int(at):int(at)+len(data)]=data;return 'loaded'
    if text.startswith('R'):
     sector=int(text[1:])
     if sector==0:return 'data:'+mbr.hex()
     with image.open('rb') as f:f.seek((sector-2048)*512);return 'data:'+f.read(512).hex()
    if text.startswith('W'):
     with image.open('r+b') as f:f.seek((int(text[1:])-2048)*512);f.write(scratch)
     return 'write_token=0x05 accepted=1 busy_done=1'
    raise AssertionError(text)
   source=folder/'LOG_TEST.csv';source.write_text('seq,value\n1,9.81\n');storage=SDStorage(folder/'journals');storage.status={};storage.copy(source,call)
   self.assertTrue(storage.status['verified'])
   with PyFatFS(str(image),read_only=True) as fs:
    self.assertEqual(fs.readtext('/KEEP.TXT'),'existing data');self.assertEqual(fs.readbytes('/ECOLOG/LOG_TEST.csv'),source.read_bytes())
 def test_can_batch_uses_value_at_each_sample_not_future_frame(self):
  config=Configuration(signals=[Signal(name='RPM',channel=1,can_id=256,byte_offset=0,data_type='uint16')])
  decoder=HardwareDecoder();batch=self.batch()
  batch['can']=[[1990,1,256,0,0,'e803'],[2020,1,256,0,0,'d007']]
  batch['rows']=[[1,2000,''],[2,2030,'']]
  samples,_=decoder.decode(self.state(),batch,config)
  self.assertEqual([s['values']['RPM'] for s in samples],[1000,2000])
  batch={'can':[[2050,1,256,0,0,'b80b']], 'rows':[[3,2040,''],[4,2060,''],[5,3100,'']]}
  samples,_=decoder.decode(self.state(),batch,config)
  self.assertEqual([s['values']['RPM'] for s in samples],[2000,3000,None])
