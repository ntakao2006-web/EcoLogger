import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
import device_agent as agent


class DeviceTests(unittest.TestCase):
    def test_nmcli_escaped_network_names(self):
        self.assertEqual(agent.nm_fields(r'*:Network\: A:82:WPA2'),['*','Network: A','82','WPA2'])
    def test_wifi_secret_not_in_arguments_and_failed_profile_cleanup(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory);keep=path/'existing.nmconnection';keep.write_text('existing')
            calls=[]
            def run(args,timeout=12):
                calls.append(args)
                if 'up' in args:raise ValueError('Connection failure')
                return ''
            with patch.object(agent,'NM_DIR',path),patch.object(agent,'command',side_effect=run),patch.object(agent.subprocess,'run'):
                with self.assertRaises(ValueError):agent.wifi_connect({'ssid':'test ssid','password':'test passphrase','security':'wpa-psk'})
            self.assertEqual(list(path.iterdir()),[keep])
            self.assertNotIn('test passphrase',str(calls))
    def test_wifi_success_uses_restricted_file(self):
        with tempfile.TemporaryDirectory() as directory:
            path=Path(directory)
            with patch.object(agent,'NM_DIR',path),patch.object(agent,'command',return_value=''),patch.object(agent,'wifi_status',return_value={'addresses':['192.0.2.2']}):
                result=agent.wifi_connect({'ssid':'test ssid','password':'test passphrase','security':'wpa-psk'})
            self.assertTrue(result['connected']);self.assertNotIn('password',json.dumps(result))
            text=next(path.iterdir()).read_text();self.assertIn('psk=test\\spassphrase',text);self.assertIn('autoconnect=true',text)
    def test_wifi_validation(self):
        for value in [{'ssid':'','password':'abcdefgh'},{'ssid':'x','password':'short'},{'ssid':'x','security':'enterprise'},{'ssid':'x'*33,'security':'open'}]:
            with self.assertRaises(ValueError):agent.wifi_connect(value)
    def test_metrics_cpu_memory_and_process_deltas(self):
        with tempfile.TemporaryDirectory() as directory:
            root=Path(directory);proc=root/'proc';proc.mkdir();(proc/'123').mkdir();(root/'sys/class/thermal').mkdir(parents=True)
            (proc/'meminfo').write_text('MemTotal: 1000 kB\nMemAvailable: 400 kB\nSwapTotal: 200 kB\nSwapFree: 180 kB\n');(proc/'uptime').write_text('10.0 5.0')
            def stat(ticks):
                parts=['0']*22;parts[0]='S';parts[11]=str(ticks);parts[12]='0';parts[19]='12345';parts[21]='10';return '123 (worker) '+' '.join(parts)
            (proc/'stat').write_text('cpu 100 0 100 800 0 0 0 0');(proc/'123/stat').write_text(stat(10))
            with patch.object(agent,'Path',side_effect=lambda p:root/str(p).lstrip('/')),patch.object(agent.os,'sysconf',side_effect=lambda name:100 if name=='SC_CLK_TCK' else 4096,create=True),patch.object(agent.os,'getloadavg',return_value=(0,0,0),create=True),patch.object(agent.shutil,'disk_usage',return_value=type('Disk',(),{'total':1000,'free':500})()),patch.object(agent.time,'monotonic',side_effect=[10,13,13]):
                metrics=agent.Metrics();metrics.sample();(proc/'stat').write_text('cpu 120 0 120 860 0 0 0 0');(proc/'123/stat').write_text(stat(20));metrics.sample();value=metrics.get()
            self.assertEqual(value['cpu_percent'],40);self.assertEqual(value['memory_used'],600*1024);self.assertEqual(value['processes'][0]['rss_bytes'],40960);self.assertEqual(value['processes'][0]['cpu_percent'],3.3)
    def test_clock_step_and_pll(self):
        """SP-17: a step takes the difference off the clock as it is now; small ones go to the kernel PLL in ns."""
        sets=[];given=[]
        now=1_796_000_000*10**9
        with patch.object(agent,'adjtimex',side_effect=given.append),patch.object(agent.time,'clock_gettime_ns',return_value=now,create=True),             patch.object(agent.time,'clock_settime_ns',side_effect=lambda c,v:sets.append(v),create=True),patch.object(agent.time,'CLOCK_REALTIME',0,create=True):
            agent.clock_adjust({'mode':'step','offset_s':-23591.5})  # 6 h 33 min behind
            self.assertEqual(sets,[now+23_591_500_000_000]);self.assertEqual(given[-1].offset,0)
            agent.clock_adjust({'mode':'pll','offset_s':0.0021})
            tx=given[-1]
            self.assertEqual(tx.offset,-2_100_000);self.assertEqual(tx.status,agent.STA_PLL)
            self.assertEqual(tx.modes,agent.ADJ_OFFSET|agent.ADJ_STATUS|agent.ADJ_NANO|agent.ADJ_TIMECONST|agent.ADJ_MAXERROR|agent.ADJ_ESTERROR)
            for bad in [{'mode':'pll','offset_s':0.6},{'mode':'set','offset_s':1},{'mode':'step','offset_s':'1'},{'mode':'step','offset_s':float('nan')},
                        {'mode':'step','offset_s':now/1e9-agent.EARLIEST+10},{'mode':'step','offset_s':True}]:
                with self.assertRaises(ValueError):agent.clock_adjust(bad)
            self.assertEqual(len(sets),1)
        calls=[]
        with patch.object(agent,'command',side_effect=lambda a,t=12:calls.append(a) or ''):
            agent.clock_ntp({'enabled':False});agent.clock_ntp({'enabled':True})
            with self.assertRaises(ValueError):agent.clock_ntp({'enabled':'no'})
        self.assertEqual(calls,[['systemctl','stop','systemd-timesyncd.service'],['systemctl','start','systemd-timesyncd.service']])
        if agent.ctypes.sizeof(agent.ctypes.c_long)==8:self.assertEqual(agent.ctypes.sizeof(agent.Timex),208)  # struct timex on 64-bit Linux (the UNO Q)

class RebootTests(unittest.TestCase):
    def test_reboot_without_waiting_and_nothing_else(self):
        calls=[]
        with patch.object(agent,'command',side_effect=lambda args,timeout=12:calls.append(args) or ''):
            self.assertEqual(agent.reboot({}),{'rebooting':True})
            with self.assertRaises(ValueError):agent.reboot({'now':True})
        self.assertEqual(calls,[['systemctl','--no-block','reboot']])

if __name__=='__main__':unittest.main(verbosity=2)
