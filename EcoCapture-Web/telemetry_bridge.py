"""Async, read-only MessagePack-RPC client for Arduino Router's local socket."""
import asyncio
import msgpack
import json
import time

URGENT_AFTER = 2  # calls of a call_many before it gives way to a waiting urgent call


class TelemetryBridge:
    def __init__(self, path='/var/run/arduino-router.sock'):
        self.path = path
        self.reader = self.writer = None
        self.sequence = 0
        self.lock = asyncio.Lock()
        self.command_lock = asyncio.Lock()
        self.next_sector = None
        # Calls and seconds the lock was held, per method, since the last usage() (2026-12-04: the
        # collect loop's logger.take waits behind the LTE polls).
        self.usage_by = {}
        self.urgent = 0  # urgent calls waiting for the lock (call(..., urgent=True))
        self.usage_since = time.monotonic()

    def _count(self, method, started, n=1):
        entry = self.usage_by.setdefault(method, [0, 0.0])
        entry[0] += n
        entry[1] += time.monotonic() - started

    def usage(self, window=5.0):
        """Per method: calls a second and the share of time it held the lock, over the last full
        window (any number of readers can ask; the counts restart once a window is over)."""
        now = time.monotonic()
        if now - self.usage_since >= window:
            span = now - self.usage_since
            self.usage_last = {m: {'per_s': round(n / span, 1), 'busy': round(s / span, 3)}
                               for m, (n, s) in self.usage_by.items()}
            self.usage_by, self.usage_since = {}, now
        return getattr(self, 'usage_last', {})

    async def close(self):
        if self.writer:
            self.writer.close()
        self.reader = self.writer = None
        self.next_sector = None

    async def read(self):
        return await self.call("ecologger.read")

    async def call_many(self, method, arglists, stop=None):
        """Several calls of one method under one hold of the lock, in order. Stops after a result for
        which stop(result) is true. For the LTE writes (sim7070.py): one 18-byte call per turn of the
        lock gave one call per collect loop (~70 ms with vehicle CAN flowing, 2026-12-03).
        Hands the lock over after URGENT_AFTER calls when an urgent call (the collect loop's
        logger.take) is waiting: an LTE call takes ~17 ms on the MCU, four held the take back ~70 ms
        (2026-12-04). The caller gets the results so far and goes on with the rest."""
        out = []
        async with self.lock:
            started = time.monotonic()
            try:
                for args in arglists:
                    result = await self._call(method, args)
                    out.append(result)
                    if stop and stop(result):
                        break
                    if self.urgent and len(out) >= URGENT_AFTER:
                        break
            finally:
                self._count(method, started, len(out))
        return out

    async def call(self, method, args=None, urgent=False):
        if urgent:
            self.urgent += 1
        try:
            await self.lock.acquire()
        finally:
            if urgent:
                self.urgent -= 1
        try:
            started = time.monotonic()
            try:
                return await self._call(method, args or [])
            finally:
                self._count(method, started)
        finally:
            self.lock.release()

    async def call_timed(self, method):
        """(result, time.time() just before the request was written, time.time() once the reply was in, request
        bytes, reply bytes): for gnss_clock.py (SP-17), which puts the STM32's answer on Linux's clock."""
        timing = []
        async with self.lock:
            started = time.monotonic()
            try:
                result = await self._call(method, [], timing)
            finally:
                self._count(method, started)
        return (result, *timing)

    async def _call(self, method, args, timing=None):
        try:
            async with asyncio.timeout(5):
                self.sequence += 1
                packet=msgpack.packb([0,self.sequence,method,args])
                if len(packet)>64:
                    raise ValueError('MCU request exceeds the 64-byte UART receive buffer')
                if self.writer is None:
                    self.reader, self.writer = await asyncio.open_unix_connection(self.path)
                sent = time.time()
                self.writer.write(packet)
                await self.writer.drain()
                unpacker = msgpack.Unpacker(raw=False, max_buffer_size=65536)
                while True:
                    chunk = await self.reader.read(4096)
                    if not chunk:
                        raise ConnectionError('Arduino Router disconnected')
                    unpacker.feed(chunk)
                    for reply in unpacker:
                        if not isinstance(reply, list) or len(reply) != 4 or reply[:2] != [1, self.sequence]:
                            raise ValueError('Unexpected Arduino Router response')
                        if reply[2] is not None:
                            raise ValueError(f'Arduino Router: {reply[2]}')
                        if timing is not None:
                            timing += [sent, time.time(), len(packet), len(msgpack.packb(reply))]
                        return reply[3]
        except BaseException:
            await self.close()
            raise

    async def sector(self, lba):
        async with self.command_lock:
            if lba != self.next_sector:
                if await self._command('R'+str(lba))!='sector ready':raise OSError('SD sector not ready')
            value=await self.call('logger.sdread')
            if not isinstance(value,str) or len(value)!=1024:
                self.next_sector=None
                raise OSError('SD read failed: '+str(value))
            self.next_sector=lba+1
            return 'data:'+value

    async def command(self, text):
        async with self.command_lock:
            self.next_sector=None
            return await self._command(text)

    async def _command(self, text):
        before=json.loads(await self.call('logger.status'))['completed']
        if await self.call('logger.command',[text]) != 0:
            raise RuntimeError('MCU command queue is busy')
        for _ in range(1000):
            await asyncio.sleep(.02)
            state=json.loads(await self.call('logger.status'))
            if state['completed'] != before:return state['result']
        raise TimeoutError('MCU command did not complete')
