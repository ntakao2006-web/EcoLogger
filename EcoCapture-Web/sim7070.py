"""SIM7070 AT socket transport over the existing, serialized RouterBridge.

No PPP or Linux internet route. 18-byte RPC chunks fit the MCU's 64-byte RX ring.
AT text and Podium keys are never logged or exposed in status.
"""
import asyncio
import json
import re
import time

# AT+CARECV reads at most 1460 bytes (SIM7070 AT manual). It was 512 until 2026-11-06:
# one 512-byte read per 2 s poll is ~256 B/s, below what the relay can send (its echo of
# the logger's own telemetry is ~1 kB/s on the team image), so pongs queued behind it and
# the link dropped every ~20 s. The MCU's LTE receive ring is 4096 bytes.
CARECV_MAX=1460
CARECV_DRAIN=4
# Operations whose modem reply may be kept for status/events when the modem says ERROR
# (2026-12-03: AT+CASEND was refused mid-stream and on every reconnect for ~7 min, and
# nothing showed why). Commands carrying the APN, user or password are not in this list.
REPLY_SAFE={'AT+CASEND','AT+CASTATE','AT+CARECV','AT+CAOPEN','AT+CAACK','AT+CPSI','AT+CSQ',
            'AT+CNACT','AT+CGATT','AT+CPIN','AT+CFUN','AT+CPSMS','AT+CEDRXS','AT+CSSLCFG','AT+CASSLCFG'}
REPLY_MAX=160
# AT+CASEND=<cid>,<datalen>[,<inputtime>]: the data must arrive within <inputtime> ms of the '>',
# 5000 ms by default (SIM7080 Series AT Command Manual V1.02, 12.2.5; same CA* commands as the
# SIM7070). Through the MCU the data goes in 18-byte RPCs, about 90-110 ms each on 2026-12-03
# (129 bytes took 0.7-0.9 s), so a 1024-byte part took about 6 s and the modem said ERROR: the
# mid-stream drops and the refusals on reconnect (meta is over 1 kB). Parts are now smaller and
# the window longer, where the modem takes it (this SIM7070G refuses <inputtime>: it keeps 5 s).
# 512-byte parts still took up to 3.9 s with EcoCapture busy (7.6 ms a byte), so 320 (about 2.4 s).
CASEND_PART=320
CASEND_INPUT_MS=30000
# 18-byte LTE writes per hold of the bridge lock. 4 holds the collect loop's logger.take back by a few
# RPCs (~72 bytes); the MCU queues keep about 0.5 s of IMU rows and CAN frames.
LTE_WRITE_BURST=4

class LTEUART:
    def __init__(self,bridge):self.bridge=bridge;self.overflow=None
    async def power(self,on):
        if await self.bridge.call('logger.ltex',['P1' if on else 'P0'])!=0:raise OSError('LTE power command rejected')
        if not on:
            until=time.monotonic()+2
            while json.loads(await self.bridge.call('logger.lter'))['power']:
                if time.monotonic()>until:raise TimeoutError('LTE power off timeout')
                await asyncio.sleep(.01)
    async def read(self):
        status=json.loads(await self.bridge.call('logger.lter'))
        if self.overflow is None:self.overflow=status['overflows']
        if status['overflows']!=self.overflow:raise OSError('LTE receive overflow')
        return bytes.fromhex(status['rx'])
    async def write(self,data):
        chunks=[data[at:at+18].hex() for at in range(0,len(data),18)]
        many=getattr(self.bridge,'call_many',None)
        i=0;until=time.monotonic()+5
        while i<len(chunks):
            # Up to LTE_WRITE_BURST chunks per hold of the bridge lock (telemetry_bridge.call_many).
            group=chunks[i:i+LTE_WRITE_BURST]
            if many:rcs=await many('logger.ltex',[[c] for c in group],stop=lambda rc:rc!=0)
            else:rcs=[await self.bridge.call('logger.ltex',[group[0]])]
            ok=0
            for rc in rcs:
                if rc!=0:break
                ok+=1
            i+=ok
            if ok:until=time.monotonic()+5
            if ok<len(rcs):
                rc=rcs[ok]
                # -1: the MCU's 512-byte transmit ring is full; wait for the modem UART to drain it.
                if rc!=-1 or time.monotonic()>until:raise OSError('LTE UART transmit rejected')
                await asyncio.sleep(.005)

class SIM7070:
    inputtime_refused=False  # remembered for the process: the same modem refuses it on every connection
    def __init__(self,bridge=None,uart=None):
        self.uart=uart or LTEUART(bridge);self.buffer=bytearray();self.stream=bytearray();self.sent=0
        # Seconds spent in each connect phase, and the modem's network-mode settings
        # (power-on to telemetry took 2+ min on 2026-10-19; this shows where).
        self.timings={};self.modem={};self._phase_at=None
        # Latest radio quality (AT+CPSI?, AT+CSQ), to compare LTE antennas (2026-10-21).
        self.radio={}
        self.phase='idle'
        self.operation='idle'
        # Where the time of a send goes (seconds summed over sends; 2026-12-03, to speed up the stream)
        # and the modem's reply the last time it said ERROR (REPLY_SAFE operations only).
        self.stats={'sends':0,'casends':0,'bytes':0,'prompt_s':0.0,'write_s':0.0,'ok_s':0.0,'recv_n':0,'recv_s':0.0}
        self.last_error_reply=None
        self.inputtime=None if SIM7070.inputtime_refused else CASEND_INPUT_MS
        self.progress_at=0.0
    @property
    def phase(self):return self._phase
    @phase.setter
    def phase(self,value):
        now=time.monotonic()
        if self._phase_at is not None:self.timings[self._phase]=round(self.timings.get(self._phase,0)+now-self._phase_at,1)
        self._phase=value;self._phase_at=now
    async def pump(self):
        self.buffer.extend(await self.uart.read())
        if len(self.buffer)>16384:raise OSError('Modem response too large')
        # An unsolicited socket/PDP closure is fatal even during another command.
        if b'+CASTATE: 0,0' in self.buffer or b'+APP PDP: 0,DEACTIVE' in self.buffer:
            raise ConnectionError('Cellular connection closed')
    async def wait(self,marker,timeout=5):
        until=time.monotonic()+timeout
        while True:
            if marker in self.buffer:return bytes(self.buffer)
            if b'\r\nERROR\r\n' in self.buffer or b'+CME ERROR:' in self.buffer:
                if self.operation in REPLY_SAFE:
                    # Read the rest of the error line (the code after '+CME ERROR:') before keeping it.
                    for _ in range(10):
                        if self.buffer.endswith(b'\r\n'):break
                        await self.pump();await asyncio.sleep(.01)
                self.keep_reply();raise OSError('Modem rejected operation')
            if time.monotonic()>=until:self.keep_reply();raise TimeoutError('Modem response timeout')
            await self.pump();await asyncio.sleep(.01)
    def keep_reply(self):
        if self.operation not in REPLY_SAFE:return
        text=bytes(self.buffer[-REPLY_MAX:]).decode('ascii','replace')
        self.last_error_reply={'operation':self.operation,'phase':self.phase,'at':round(time.time(),3),
                               'reply':''.join(c if 32<=ord(c)<127 else '|' for c in text)}
    async def command(self,text,timeout=5):
        self.operation=text.split('=')[0].split('?')[0]
        self.buffer.clear()
        await self.uart.write(text.encode('ascii')+b'\r')
        return await self.wait(b'\r\nOK\r\n',timeout)
    async def connect(self,config,endpoint=None):
        # endpoint=(host,port,tls) of the relay server. Sending straight to Podium is gone (SP-9-4, 2026-11-13),
        # so there is no default any more.
        if not endpoint:raise ValueError('No relay endpoint')
        host,port,tls=endpoint
        self.phase='modem_initialization'
        await self.uart.power(True)
        await asyncio.sleep(3)
        # Autobaud synchronization; no persistent baud setting is changed here.
        for attempt in range(5):
            try:await self.command('AT');break
            except (OSError,TimeoutError):
                if attempt==4:raise
        await self.command('ATE0')
        for query in ('AT+CNMP?','AT+CMNB?'):
            # Which radio access technologies the modem searches.
            with __import__('contextlib').suppress(OSError,TimeoutError):
                match=re.search(rb'\+(CNMP|CMNB):\s*(\d+)',await self.command(query))
                if match:self.modem[match[1].decode().lower()]=int(match[2])
        await self.command('AT+IFC=2,2')
        await self.command('AT+CFUN=0',10)
        # Search LTE-M only (user decision 2026-10-20). As delivered the modem also
        # scans GSM and NB-IoT (CNMP 51, CMNB 3): Japan has no GSM, the SIM is used on
        # LTE-M only, and Germany's carriers have LTE-M, so those scans only delay
        # attach after a move. The modem keeps these settings; written only on change.
        for setting,value in (('cnmp',38),('cmnb',1)):
            if self.modem.get(setting)!=value:
                with __import__('contextlib').suppress(OSError,TimeoutError):
                    await self.command(f'AT+{setting.upper()}={value}')
                    self.modem[f'{setting}_set']=value
        await self.command(f'AT+CGDCONT=1,"IP","{config.apn}"')
        await self.command('AT+CFUN=1',15)
        # CFUN=1 returns before the SIM is ready on the real SIM7070G.
        until=time.monotonic()+20
        self.phase='sim_ready'
        while True:
            try:sim=await self.command('AT+CPIN?')
            except OSError:
                # During SIM startup this firmware reports plain ERROR.
                # Do not hide transport faults, PIN/PUK requirements, or CME errors.
                if b'\r\nERROR\r\n' not in self.buffer or time.monotonic()>until:raise
                await asyncio.sleep(.5)
                continue
            if re.search(rb'\+CPIN:\s*READY\b',sim):break
            if b'SIM PIN' in sim or b'SIM PUK' in sim:raise OSError('SIM locked')
            if time.monotonic()>until:raise OSError('SIM unavailable')
            await asyncio.sleep(.5)
        until=time.monotonic()+150
        self.phase='network_registration'
        while True:
            attached=await self.command('AT+CGATT?')
            if re.search(rb'\+CGATT:\s*1\b',attached):break
            if time.monotonic()>until:raise TimeoutError('Network registration timeout')
            await asyncio.sleep(1)
        await self.read_radio()
        # Firmware 1951B14 rejects these during RF/SIM initialization.
        await self.command('AT+CPSMS=0')
        self.phase='pdp_activation'
        await self.command('AT+CEDRXS=0')
        cnc=f'AT+CNCFG=0,1,"{config.apn}"'
        if config.username or config.password:cnc+=f',"{config.username}","{config.password}",1'
        await self.command(cnc)
        await self.command('AT+CNACT=0,1',30)
        until=time.monotonic()+30
        while True:
            pdp=await self.command('AT+CNACT?')
            if re.search(rb'\+CNACT:\s*0,1,"(?!0\.0\.0\.0)[^"]+"',pdp):break
            if time.monotonic()>until:raise TimeoutError('PDP activation timeout')
            await asyncio.sleep(1)
        if tls:
            # TLS runs inside the modem. These settings are the ones the team's
            # ecorun-talk uses against Tailscale Funnel (TLS 1.2, ECDHE-ECDSA-
            # AES128-GCM); the server certificate is not verified (no CA loaded).
            await self.command('AT+CSSLCFG="SSLVERSION",0,3')
            await self.command('AT+CSSLCFG="IGNORERTCTIME",0,1')
            await self.command(f'AT+CSSLCFG="SNI",0,"{host}"')
            await self.command('AT+CSSLCFG="CIPHERSUITE",0,0,0xC02B')
            await self.command('AT+CASSLCFG=0,"SSL",1')
            await self.command('AT+CASSLCFG=0,"CRINDEX",0')
        else:await self.command('AT+CASSLCFG=0,"SSL",0')
        self.phase='relay_connect' if endpoint else 'podium_tcp_connect'
        await self.command(f'AT+CAOPEN=0,0,"TCP","{host}",{port}',30)
        response=await self.wait(b'+CAOPEN:',30)
        # URC may follow the final OK or be fragmented across UART reads.
        until=time.monotonic()+30
        while not re.search(rb'\+CAOPEN:\s*0,\d+\r\n',response):
            if time.monotonic()>until:raise TimeoutError('Socket open response timeout')
            await self.pump();response=bytes(self.buffer);await asyncio.sleep(.01)
        if not re.search(rb'\+CAOPEN:\s*0,0\r\n',response):raise OSError('Socket open failed')
        self.phase='relay_handshake' if endpoint else 'podium_authentication'
    def casend(self,n):
        return (f'AT+CASEND=0,{n}'+(f',{self.inputtime}' if self.inputtime else '')+'\r').encode('ascii')
    async def send(self,data):
        # One TCP stream message can span multiple CASENDs, including large meta.
        st=self.stats
        for at in range(0,len(data),CASEND_PART):
            self.operation='AT+CASEND'
            part=data[at:at+CASEND_PART]
            self.buffer.clear()
            t0=time.monotonic()
            await self.uart.write(self.casend(len(part)))
            try:await self.wait(b'>',10)
            except OSError:
                # A modem that does not take <inputtime> refuses the command itself (no '>'):
                # fall back to the default 5 s for the rest of this connection.
                if not self.inputtime or b'>' in self.buffer:raise
                self.inputtime=None;st['inputtime_refused']=1;SIM7070.inputtime_refused=True;self.last_error_reply=None
                self.buffer.clear();await self.uart.write(self.casend(len(part)))
                await self.wait(b'>',10)
            t1=time.monotonic()
            self.buffer.clear();await self.uart.write(part)
            t2=time.monotonic()
            await self.wait(b'\r\nOK\r\n',15)
            t3=time.monotonic()
            st['casends']+=1;st['bytes']+=len(part)
            st['prompt_s']+=t1-t0;st['write_s']+=t2-t1;st['ok_s']+=t3-t2
            st['write_max_s']=max(st.get('write_max_s',0.0),t2-t1)
            self.progress_at=t3  # bytes are flowing (the sending light, podium.py status)
        st['sends']+=1
        self.sent+=1
        if self.sent%100==0:
            state=await self.command('AT+CASTATE?')
            if not re.search(rb'\+CASTATE:\s*0,1\b',state):raise ConnectionError('Socket no longer connected')
        if self.sent%25==0:await self.read_radio()
    async def read_radio(self):
        # Best effort: a failed query must not drop the link. CPSI on LTE ends with
        # ...,<RSRQ>,<RSRP>,<RSSI>,<RSSNR> (SIM7070 AT manual).
        radio={'at':round(time.time())}
        with __import__('contextlib').suppress(OSError,TimeoutError):
            line=re.search(rb'\+CPSI:\s*([^\r\n]*)',await self.command('AT+CPSI?'))
            if line:
                cpsi=line[1].decode(errors='replace');radio['cpsi']=cpsi
                fields=cpsi.split(',')
                band=next((f for f in fields if 'BAND' in f.upper()),None)
                if band:radio['band']=band
                with __import__('contextlib').suppress(ValueError):
                    if len(fields)>=14:radio.update(zip(('rsrq','rsrp','rssi','sinr'),map(int,fields[-4:])))
        with __import__('contextlib').suppress(OSError,TimeoutError):
            csq=re.search(rb'\+CSQ:\s*(\d+),',await self.command('AT+CSQ'))
            if csq:radio['csq']=int(csq[1])
        self.radio=radio
    async def receive(self,until):
        t0=time.monotonic()
        try:response=await self.command(f'AT+CARECV=0,{CARECV_MAX}')
        finally:self.stats['recv_n']+=1;self.stats['recv_s']+=time.monotonic()-t0
        # SIMCom V1.03 uses +CARECV: <length>,<raw payload>, not a line string.
        match=re.search(rb'\+CARECV:\s*(\d+),',response)
        if not match:return b''
        n=int(match[1])
        if n>CARECV_MAX:raise ValueError('Invalid socket receive length')
        while len(self.buffer)<match.end()+n:
            if time.monotonic()>until:raise TimeoutError('Truncated socket payload')
            await self.pump()
        return bytes(self.buffer[match.end():match.end()+n])
    async def read_some(self,wait=0):
        # One relay poll; `wait` only mirrors the socket transport's signature. Read until the
        # modem has nothing left (up to CARECV_DRAIN reads): a relay that sends more than one
        # read per poll otherwise builds a backlog that delays its pongs past the silent limit
        # (2026-11-06, ~1 kB/s of echoed telemetry). The modem hands out about one TCP segment
        # per read (~1 kB seen), so a short read does not mean the backlog is empty.
        data=bytes(self.stream);self.stream.clear();until=time.monotonic()+20
        for _ in range(CARECV_DRAIN):
            part=await self.receive(until);data+=part
            if not part:break
        return data
    async def readline(self):
        until=time.monotonic()+20
        while b'\n' not in self.stream:
            self.stream.extend(await self.receive(until))
            if len(self.stream)>4096:raise ValueError('Podium response too large')
            if time.monotonic()>until:raise TimeoutError('Podium auth response timeout')
            await asyncio.sleep(.05)
        end=self.stream.index(b'\n')+1
        result=bytes(self.stream[:end]);del self.stream[:end];return result
    async def close(self):
        # Also clears partial CASEND input and power-key state after cancellation.
        await self.uart.power(False)
