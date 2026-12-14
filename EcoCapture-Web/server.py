"""EcoLogger V2: STM32 Bridge -> local CSV + REST/WebSocket. No host-generated telemetry."""
import asyncio
import csv
import hashlib
import json
import math
import os
import re
import shutil
import time
import uuid
import httpx
from collections import deque
from contextlib import asynccontextmanager, suppress
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse

from fastapi import FastAPI, HTTPException, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel
from sd_storage import SDStorage
from sd_timestamp import stamp_logs
from models import CHANNELS, LAP_CHANNELS, Configuration, log_value, signal_columns, validate_sample
from podium import PodiumSender, utc_milliseconds
from dock import DockWatch
from remote_command import REBOOT_DELAY_S, RemoteCommands, standing_refusal
import field
import gnss_clock
from lap import LapLine, LapTimer, line_qr
from imu_mount import ImuMount
import video_store

ROOT = Path(os.environ.get("ECOCAPTURE_DATA", "/data"))
ROOT.mkdir(parents=True, exist_ok=True)
LOGS = ROOT / "logs"
LOGS.mkdir(exist_ok=True)
CONFIG_PATH = ROOT / "config.json"
RESERVE_BYTES = 256 * 1024 * 1024
# SP-24: the clock has no battery, so a boot starts at the time it was last switched off and is put right some 13 s into
# the log (the GNSS pulse, gnss_clock.py, or NTP; 12/7: 2-4 min off in the day, 9.3 h at night). A change of the wall clock
# against the monotonic one of this much is a step: the log's start is put right in its .meta.json (clock_steps), and in
# its name while it is this young (nobody has collected it yet)
CLOCK_STEP_S = 1.0
RENAME_WITHIN_S = 120.0
# Dashcam-style retention: below this free space, delete onboard videos and drive
# logs together in the recorder's order (video_store.py: collected ones first, then
# the oldest; ~4.6 GB/h of video, ~0.3 GB/h of logs), so the most recent hours stay.
# Never the log or video being written, nor anything protected and uncollected. The
# drive logs are also on the shield's SD card. RESERVE_BYTES stays as the hard floor.
KEEP_FREE_BYTES = int(os.environ.get("ECOCAPTURE_KEEP_FREE_BYTES", 1024 * 1024 * 1024))
# Burned-in onboard video (tools/unoq_overlay_enc/overlay_rec.c): <session>_<NN>.ts + .csv,
# with the recorder's state in .recording (unoq_video_check_procedure.md 5-17). The log
# being written is named in LOGS/.recording the same way, so the recorder leaves it alone.
VIDEOS = ROOT / "video"
AUTO_START_RETRY_S = 5.0  # power-on recording: wait between tries while it is refused
LOG_BYTES_PER_MIN = 5e6  # measured 2026-11-03: about 0.3 GB/h of CSV and CAN log while recording
PUBLIC_DIR=ROOT/'public'
# Shortest gap between two logger.take calls: the dash reads at 10 Hz and the overlay at 25 Hz; quicker
# takes only add calls on the router.
TAKE_MIN_S=0.03
PUBLIC_DIR.mkdir(exist_ok=True)


_video_cache = [0.0, None]


def video_status(logging_active=False):
    """Onboard video summary for /api/status (and EcoCapture DASH), refreshed every 5 s."""
    now = time.monotonic()
    if _video_cache[1] is None or now - _video_cache[0] >= 5:
        store = video_store.scan(VIDEOS)
        free = shutil.disk_usage(ROOT).free
        uncollected = [c for c in store.chapters if not c.collected and not c.active]
        _video_cache[:] = [now, {
            "recording": store.alive, "file": store.active_file, "session": store.current_session,
            "minutes_left": round(store.minutes_left(free, other_bytes_per_min=LOG_BYTES_PER_MIN if logging_active else 0)),
            "evict": store.evict_risk(free, other_bytes_per_min=LOG_BYTES_PER_MIN if logging_active else 0),
            "record_min": store.record_minutes(free, other_bytes_per_min=LOG_BYTES_PER_MIN if logging_active else 0),
            "held_min": store.held_minutes(),  # minutes of video on the device now (SP-34)
            "chapters": len(store.chapters), "uncollected": len(uncollected),
            "uncollected_bytes": sum(c.size for c in uncollected),
            "kept_sessions": len({c.session for c in store.chapters if c.kept}),
            "logs": len(store.logs), "logs_bytes": sum(g.size for g in store.logs),
            "logs_uncollected": sum(1 for g in store.logs if not g.collected and not g.active)}]
    return _video_cache[1]


def camera_label(video):
    """The camera item of /api/status sensors (SP-33): from the recording, which runs apart from the STM32 data.
    Linux sees no camera without the recording service, so a stopped recording says only that."""
    return "録画中" if video.get("recording") else "録画していません"


def atomic_json(path, data):
    temp = path.with_suffix(path.suffix + ".tmp")
    with temp.open("w", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2, allow_nan=False)
        stream.flush()
        os.fsync(stream.fileno())
    temp.replace(path)


class Recorder:
    def __init__(self):
        self.file = None
        self.can_file = None
        self.writer = None
        self.can_columns = []
        self.name = None
        self.rows = 0
        self.started = None
        self.started_mono = None
        self.error = None
        self.last_sync = 0
        self.last_check = 0
        self.last_state = 0
        self.last_mount = None
        self.clock_base = 0.0
        self.clock_steps = []

    def write_state(self):
        """LOGS/.recording: the log being written, for the recorder and the collector (video_store.py)."""
        if not self.file:
            return
        temp = LOGS / '.recording.tmp'
        with suppress(OSError):
            temp.write_text(f'boot_id={video_store.boot_id()}\nfile={self.name}\nbt={video_store.boottime():.3f}\n',
                            encoding='utf-8')
            temp.replace(LOGS / '.recording')
        self.last_state = time.monotonic()

    def start(self, config, mount=None):
        if self.file:
            return
        # eMMC records independently of the SD card; old logs make room as needed.
        if self.make_room() < RESERVE_BYTES:
            raise HTTPException(507, "内蔵ストレージの空き容量が不足しています")
        self.started = datetime.now(timezone.utc).isoformat()
        self.started_mono = time.monotonic()
        self.clock_base = time.time() - self.started_mono
        self.clock_steps = []
        self.name = "LOG_" + datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ_") + uuid.uuid4().hex[:8] + ".csv"
        self.rows = 0
        self.error = None
        atomic_json(LOGS / (self.name + ".meta.json"), {
            "schema": 1, "demo": False, "source": "logger-v2-hardware", "storage": "UNO Q internal eMMC",
            "started_utc": self.started, "config": config.model_dump(),
            "mcu_generation_hz": 100, "linux_poll_target_hz": 20,
            "clock": "host_utc is Linux reception time, not GNSS time; mcu_ms wraps at 2^32",
            "units": {**{k: unit for k, (_, unit) in {**CHANNELS, **LAP_CHANNELS}.items()},
                      **{s.name: s.unit for s in config.signals if s.name not in CHANNELS}}, "state": "recording",
            "imu_axes": "AccelX/Y/Z and GyroX/Y/Z are BNO055 sensor axes. LongAccel (+ accelerating), LatAccel (+ right) "
                        "and VertAccel (+ up, gravity removed) are the car's axes from the mounting calibration in the "
                        "imu_mount column (imu_mount.py), written on the first row and whenever it changes. BNO055's own "
                        "linear acceleration and gravity estimate stay in imu_raw (bytes 32-43).",
            "imu_mount": mount
        })
        self.file = (LOGS / self.name).open("x", encoding="utf-8", newline="")
        self.can_file = (LOGS / (self.name + ".can.jsonl")).open("x",encoding="utf-8")
        self.writer = csv.writer(self.file)
        base = ["schema", "demo", "source", "host_utc", "seq", "mcu_ms", *CHANNELS,"gnss_utc","gnss_itow_ms","imu_raw","imu_temperature_C","imu_calibration","quaternion","gnss_hacc_m","imu_mount",*LAP_CHANNELS]
        self.last_mount = None
        # One column per CAN signal (fixed for the file: config cannot change while recording).
        # Signals named like a fixed channel (RPM, Speed, ...) are already written there.
        self.can_columns = [name for name in signal_columns(config) if name not in CHANNELS]
        self.writer.writerow([*base, *(name if name not in base else "CAN_" + name for name in self.can_columns)])
        self.last_sync = time.monotonic()
        self.last_check = 0
        self.write_state()

    def append(self, sample):
        if not self.file:
            return
        now = time.monotonic()
        try:
            if now - self.last_check >= 1:
                self.last_check = now
                self.check_clock(sample)
                if now - self.last_state >= 5:
                    self.write_state()
                if self.make_room() < RESERVE_BYTES:
                    raise OSError("Storage reserve reached (256 MiB)")
            # The calibration only when it changed (it is the same dict object until then).
            mount = sample.get("imu_mount")
            mount_text = "" if mount is self.last_mount else json.dumps(mount, separators=(",", ":"))
            self.last_mount = mount
            self.writer.writerow([1, int(sample["demo"]), sample["source"], sample["host_utc"], sample["seq"], sample["mcu_ms"],
                                  *(sample["values"][k] for k in CHANNELS),sample.get("gnss_utc"),sample.get("gnss_itow_ms"),sample.get("imu_raw"),sample.get("imu_temperature_C"),json.dumps(sample.get("imu_calibration")),json.dumps(sample.get("quaternion")),sample.get("gnss_hacc_m"),mount_text,*((sample.get("lap") or {}).get(k) for k in LAP_CHANNELS),
                                  *(log_value(sample.get("can_signals",{}).get(k)) for k in self.can_columns)])
            self.rows += 1
            if now - self.last_sync >= 1:
                if self.can_file:self.can_file.flush();os.fsync(self.can_file.fileno())
                self.file.flush()
                os.fsync(self.file.fileno())
                self.last_sync = now
        except OSError as exc:
            self.error = str(exc)
            self.stop()

    def check_clock(self, sample):
        """SP-24: when the wall clock has stepped since the last look (CLOCK_STEP_S), the start is worked out again from the
        monotonic clock and goes into the .meta.json with the step (clock_steps: when, how much, rows written by then, mcu_ms);
        a log under RENAME_WITHIN_S old is renamed to it too (same id; csv, CAN and meta). Rows already written keep the time
        they had: the PC joins them on mcu_ms (tools/analysis_export/export_session.py bridge_clock_steps)"""
        base = time.time() - time.monotonic()
        step = base - self.clock_base
        if abs(step) < CLOCK_STEP_S:
            return
        self.clock_base = base
        started = datetime.fromtimestamp(base + self.started_mono, timezone.utc)
        self.started = started.isoformat()
        self.clock_steps.append({"utc": datetime.fromtimestamp(time.time(), timezone.utc).isoformat(), "step_s": round(step, 3),
                                 "rows": self.rows, "mcu_ms": sample.get("mcu_ms")})
        old = self.name
        if time.monotonic() - self.started_mono <= RENAME_WITHIN_S:
            new = "LOG_" + started.strftime("%Y%m%dT%H%M%SZ_") + old[-12:]   # the id: 8 hex digits and .csv
            # closed while renamed (Windows cannot rename an open file; on Linux it costs nothing) and opened again to append
            self.file.flush();self.file.close()
            if self.can_file:self.can_file.flush();self.can_file.close()
            done = []
            try:
                for suffix in ("", ".can.jsonl", ".meta.json"):
                    if (LOGS / (old + suffix)).exists():
                        os.replace(LOGS / (old + suffix), LOGS / (new + suffix))
                        done.append(suffix)
                self.name = new
            except OSError:
                for suffix in done:   # all or nothing: the parts of one log must keep one name
                    with suppress(OSError):
                        os.replace(LOGS / (new + suffix), LOGS / (old + suffix))
            try:
                self.file = (LOGS / self.name).open("a", encoding="utf-8", newline="")
                self.writer = csv.writer(self.file)
                if self.can_file:self.can_file = (LOGS / (self.name + ".can.jsonl")).open("a", encoding="utf-8")
            except OSError:
                self.file = self.can_file = None   # append() stops the recording with the error
                raise
        try:
            path = LOGS / (self.name + ".meta.json")
            meta = json.loads(path.read_text(encoding="utf-8"))
            meta.update(started_utc=self.started, clock_steps=self.clock_steps)
            if self.name != old:
                meta.setdefault("renamed_from", old)
            atomic_json(path, meta)
        except (OSError, ValueError):
            pass
        if self.name != old:
            print(f"clock stepped {step:+.1f} s: log renamed {old} -> {self.name}", flush=True)
        self.write_state()

    def stop(self):
        if not self.file:
            return
        if self.can_file:
            self.can_file.flush();os.fsync(self.can_file.fileno());self.can_file.close();self.can_file=None
        file, self.file = self.file, None
        with suppress(OSError):
            (LOGS / '.recording').unlink()
        try:
            file.flush()
            os.fsync(file.fileno())
        except OSError as exc:
            self.error = str(exc)

        finally:
            file.close()
        try:
            path = LOGS / (self.name + ".meta.json")
            meta = json.loads(path.read_text(encoding="utf-8"))
            meta.update(state="error" if self.error else "closed", rows=self.rows,
                        ended_utc=datetime.now(timezone.utc).isoformat(), error=self.error)
            atomic_json(path, meta)
        except OSError as exc:
            self.error = str(exc)

    def make_room(self):
        free=shutil.disk_usage(ROOT).free
        if free>=KEEP_FREE_BYTES:return free
        if self.file:self.write_state()  # the recorder must see this log as being written
        if video_store.make_room(VIDEOS,KEEP_FREE_BYTES,lambda:shutil.disk_usage(ROOT).free,'ecocapture',logs=LOGS):
            free=shutil.disk_usage(ROOT).free
        return free

    def delete_log(self,path):
        # A file that cannot be removed must not stop the recording in progress.
        targets=[path.with_name(path.name+suffix) for suffix in ('','.meta.json','.can.jsonl','.sd-journal.jsonl','.ok','.keep')]
        for target in targets+[ROOT/'sd-journals'/(path.name+'.timestamps.jsonl')]:
            with suppress(OSError):
                if target.is_file() and not target.is_symlink():target.unlink()

    def status(self):
        return {"active": self.file is not None, "name": self.name, "rows": self.rows,
                "elapsed_s": time.monotonic() - self.started_mono if self.file else 0, "error": self.error}


class Runtime:
    def __init__(self):
        self.config_error = None
        try:
            self.config = Configuration.model_validate_json(CONFIG_PATH.read_text()) if CONFIG_PATH.exists() else Configuration()
        except (ValueError, OSError) as exc:
            self.config = Configuration()
            self.config_error = str(exc)
        self.sample = None
        self.received_at = 0
        self.received = 0
        self.bridge_errors = 0
        self.error = None
        self.resets = 0
        self.times = deque(maxlen=20)
        self.loop = deque(maxlen=50)  # the collect loop's last turns: (all, status, take, decode, samples s, count)
        self.profiler, self.profile_until = None, 0.0
        self.recorder = Recorder()
        self.sd = SDStorage(ROOT / "sd-journals")
        self.hardware = {}
        self.sensors = {}
        self.bridge = None
        self.clock = gnss_clock.GnssClock()  # SP-17: Linux's clock on the GNSS time pulse
        self.clock_task = None
        self.sd_files_task = None
        self.sd_files_key = None
        self.auto_started = False
        self.auto_start_task = None
        self.stopped_by_hand = False  # /api/log/stop: the power-on start stops trying
        self._frame_at = -1.0
        self._frame_text = ''
        self._telemetry_key, self._telemetry_text = None, ''
        self._free_at, self._free = -1.0, 0
        self.new_samples = asyncio.Event()
        self.podium = PodiumSender(ROOT,self)
        self.laps = LapTimer(ROOT)
        # Signed commands from the pit over LTE (remote_command.py); log_start is added below start_log.
        self.remote = RemoteCommands(ROOT, self, lambda: utc_milliseconds(self.sample) if self.sample and time.monotonic() - self.received_at < 2 else None,
                                     self.speed_now)
        self.dock = DockWatch()  # SP-7-4: a boot without the dock (no DASH, camera or microphone until a reboot)
        self.reboot_task = None
        self.mount = ImuMount(ROOT / "imu_mount.json")
        self.mount_saved_at = time.monotonic()
        self.podium_task = None
        self.podium_checking = False
        self.record_lock = asyncio.Lock()
        self.record_sd_first = None
        self.sd_note = None

    def speed_now(self):
        """km/h of a sample under 2 s old: GNSS, else the car's; None when not known (the parked demo)."""
        if not self.sample or time.monotonic() - self.received_at >= 2:
            return None
        values = self.sample.get('values') or {}
        for name in ('GPSSpeed', 'Speed'):
            value = values.get(name)
            if isinstance(value, (int, float)) and math.isfinite(value):
                return float(value)
        return None

    def status(self):
        age = time.monotonic() - self.received_at if self.sample else None
        fresh = age is not None and age < 1.0
        duration = self.times[-1][0] - self.times[0][0] if len(self.times) > 1 else 0
        video = video_status(self.recorder.file is not None)
        sensors = self.sensors if fresh else {k:"通信待ち" for k in self.sensors}
        return {"device": self.config.device_name, "version": "0.2.0", "demo": False,
                "source": "logger-v2-hardware", "connected": fresh,
                "age_ms": round(age * 1000) if age is not None else None,
                "receive_hz": round(sum(count for _,count in list(self.times)[1:]) / duration, 1) if duration and fresh else 0,
                "mcu_generation_hz": 100, "poll_target_hz": 4 if self.sd.status.get('active') else 20, "received": self.received,
                "bridge_errors": self.bridge_errors, "mcu_resets": self.resets, "error": self.error,
                "config_error": self.config_error, "storage": "internal-emmc",
                "storage_free_bytes": self.storage_free(),
                "video": video,
                "sensors": {**sensors, "camera": camera_label(video)}, "hardware": self.hardware,
                "logging": {**self.recorder.status(),"sd_warning":self.sd_warning()}, "sd_copy": self.sd.status, "podium":self.podium.status(),
                "imu_mount": self.mount.public(), "loop": self.loop_summary(), "clock": self.clock.status(),
                "dash_demo": self.remote.dash_demo,  # the parked demo asked for from the phone (remote_command.py)
                "dock": self.dock.state()}  # 'ok', 'checking' or 'missing' (dock.py)

    def podium_extra(self):
        """Channels podium.py sends along with the rows (SP-29): whether the video is recording, the minutes that can
        still be recorded and the minutes of video on the device (SP-34), for the phone's cover page without asking
        (5B live_bridge.py). From the 5 s cache."""
        video = video_status(self.recorder.file is not None)
        dock = self.dock.state()  # SP-7-4: 1 there, 0 missing; not sent while it is only being checked
        return {'VideoRec': 1 if video.get('recording') else 0, 'VideoMin': video.get('record_min'),
                'VideoHeld': video.get('held_min'), 'Dock': None if dock == 'checking' else int(dock == 'ok')}

    def loop_summary(self):
        """Medians (ms) of the collect loop's last turns, and the samples a turn takes."""
        turns=list(self.loop)
        if not turns:return None
        mid=lambda i:round(sorted(t[i] for t in turns)[len(turns)//2]*(1000 if i<5 else 1),1)  # take_ms: the wait for the take already on the wire
        return {"turn_ms":mid(0),"status_ms":mid(1),"take_ms":mid(2),"decode_ms":mid(3),"samples_ms":mid(4),"samples":mid(5),"take_bytes":mid(6),"turns":len(turns),
                "bridge":getattr(getattr(self,"bridge",None),"usage",lambda:None)()}

    async def adjust_clock(self, mode, offset):
        """Asks the root helper to take offset (Linux - UTC, seconds) off the clock: a step or the kernel PLL
        (device_agent.py POST /clock). The error as text, or None."""
        return await self.agent_post('/clock',{'mode':mode,'offset_s':offset})

    async def clock_ntp(self, enabled):
        """Starts or stops systemd-timesyncd for this boot (device_agent.py POST /clock/ntp)."""
        return await self.agent_post('/clock/ntp',{'enabled':enabled},timeout=30)

    async def reboot(self):
        """Restarts Linux REBOOT_DELAY_S from now (device_agent.py POST /reboot), so that the answer goes out first.
        The caller checks that the car stands (standing_refusal)."""
        if self.reboot_task is None:
            async def later():
                await asyncio.sleep(REBOOT_DELAY_S)
                error = await self.agent_post('/reboot', {})
                if error:
                    self.error = f'再起動できませんでした: {error}'
                self.reboot_task = None
            self.reboot_task = asyncio.create_task(later())

    async def agent_post(self, path, data, timeout=2):
        try:
            transport=httpx.AsyncHTTPTransport(uds='/run/ecocapture-admin/agent.sock')
            async with httpx.AsyncClient(transport=transport,base_url='http://agent',timeout=timeout) as client:
                response=await client.post(path,json=data)
            if response.status_code>=400:return str(response.json().get('detail',response.status_code))
            return None
        except (httpx.HTTPError,ValueError,OSError) as exc:return str(exc) or type(exc).__name__

    async def wifi_connected(self):
        """NetworkManager state of wlan0 via the host agent (Podium automatic link). None if unknown."""
        try:
            transport=httpx.AsyncHTTPTransport(uds='/run/ecocapture-admin/agent.sock')
            async with httpx.AsyncClient(transport=transport,base_url='http://agent',timeout=1.5) as client:
                response=await client.get('/wifi')
            if response.status_code>=400:return None
            data=response.json();state=str(data.get('state',''))
            # nmcli GENERAL.STATE is "100 (connected)" when up. If the format ever
            # differs, fall back to what the Web UI already uses: an IPv4 address.
            if state[:1].isdigit():return state.startswith('100')
            return bool(data.get('addresses'))
        except (httpx.HTTPError,ValueError,OSError):return None

    def sd_warning(self):
        if not self.recorder.file or not self.bridge:return None
        if (self.hardware.get('sd_logging') or self.record_sd_first is not None) and not self.hardware.get('sd_errors'):return None
        return self.sd_note or 'SDに記録されていません。本体（eMMC）には記録しています。'

    def envelope(self):
        status = self.status()
        return {"type": "telemetry", "status": status, "sample": self.sample if status["connected"] else None}

    def storage_free(self):
        now = time.monotonic()
        if now - self._free_at >= 1:
            self._free_at, self._free = now, shutil.disk_usage(ROOT).free
        return self._free

    def telemetry_text(self):
        """/api/telemetry as text, made once per new sample (and at most every 50 ms for the status's age).
        The recorded video asks 25 times a second, the dash and the RaceCapture bridge 10 times each; FastAPI's
        own encoding took about 16 ms a reply and half of this process's time went on it, so a new batch from
        the MCU waited behind the replies (2026-12-04, the dash's shift lights 0.3 s behind)."""
        key = (self.received, self.received_at, int(time.monotonic() * 20))
        if key != self._telemetry_key:
            self._telemetry_text = json.dumps(self.envelope(), ensure_ascii=False, separators=(',', ':'), allow_nan=False)
            self._telemetry_key = key
        return self._telemetry_text

    def websocket_frame(self):
        # Reuse one serialization across browsers within a display frame.
        now = time.monotonic()
        if now - self._frame_at >= 0.1:
            self._frame_text = json.dumps(self.envelope(), ensure_ascii=False, separators=(',', ':'), allow_nan=False)
            self._frame_at = now
        return self._frame_text

    async def collect(self):
        from telemetry_bridge import TelemetryBridge
        from hardware import HardwareDecoder,unpack_take
        self.bridge=bridge=TelemetryBridge();decoder=HardwareDecoder(self.mount)
        self.clock_task=asyncio.create_task(gnss_clock.run(self.clock,bridge,decoder,self.adjust_clock,self.clock_ntp))
        nav_itow=None
        configured=False
        status_at=0.0
        # The next logger.take is already on the wire while this turn decodes and records the last one
        # (2026-12-04). Taking, then decoding (~65 ms with vehicle CAN), then taking again let the UART
        # (921600, ~70% busy with CAN and IMU rows) fill up during the decode: each take grew, the turn
        # grew to ~240 ms, and the dash and the MCU queues (can_overflow) waited on it.
        pending=None;last_take=0.0
        async def take_after(delay):
            if delay>0:await asyncio.sleep(delay)
            return await bridge.call('logger.take',urgent=True)
        def next_take():
            nonlocal last_take
            delay=max(0.0,last_take+TAKE_MIN_S-time.monotonic());last_take=time.monotonic()+delay
            return asyncio.create_task(take_after(delay))
        while True:
            tick=time.monotonic()
            prof=self.profiler if self.profile_until>tick else None
            if prof:prof.enable()
            sd_active=bool(self.sd.status.get('active'))
            try:
                if not configured:
                    await bridge.command('C'+str(self.config.can_bitrate));configured=True
                # GNSS updates at 10 Hz. Repeating this large snapshot at 20 Hz
                # consumes UART bandwidth needed by vehicle CAN and IMU batches.
                t0=time.monotonic()
                if time.monotonic()-status_at>=.1:
                    self.hardware=json.loads(await bridge.call('logger.status'))
                    status_at=time.monotonic()
                t1=time.monotonic()
                if pending is None:pending=next_take()
                task,pending=pending,None
                raw=await task
                arrived=time.time()
                # SD transfers (recording stopped) keep the slow, one-at-a-time turn below.
                if not sd_active:
                    pending=next_take()
                    # Let it put its request on the wire before the decode below holds the event loop.
                    await asyncio.sleep(0)
                # Bytes from firmware since SP-21 (2026-12-07), JSON text before.
                batch=unpack_take(raw) if isinstance(raw,(bytes,bytearray)) else json.loads(raw)
                t2=time.monotonic()
                samples,self.sensors=decoder.decode(self.hardware,batch,self.config)
                if decoder.pvt and decoder.pvt['itow']!=nav_itow:  # without the time pulse: NAV-PVT arrival (gnss_clock.py)
                    nav_itow=decoder.pvt['itow'];self.clock.add_nav(nav_itow,decoder.gps_base,arrived)
                t3=time.monotonic()
                self.sensors['lte']=self.podium.status()['message']
                if self.recorder.can_file:
                    for frame in decoder.last_can:self.recorder.can_file.write(json.dumps(frame)+"\n")
                for sample in samples:
                    sample=validate_sample(sample)
                    if self.sample and sample['mcu_ms'] < self.sample['mcu_ms']:self.resets+=1;configured=False
                    sample['host_utc']=datetime.now(timezone.utc).isoformat()
                    sample['lap']=self.laps.update(sample)
                    self.sample=sample;self.received_at=time.monotonic();self.received+=1
                    if not self.auto_started and self.config.auto_record:
                        self.auto_started=True
                        self.auto_start_task=asyncio.create_task(self.start_on_boot())
                    self.recorder.append(sample)
                if samples:
                    self.remote.watch_speed()  # moving switches the parked demo off
                    self.times.append((self.received_at,len(samples)))
                    # Wake the readers waiting in /api/telemetry/next (the dash) now, not at their next poll.
                    self.new_samples.set();self.new_samples=asyncio.Event()
                t4=time.monotonic()
                # Where one turn of this loop goes (2026-12-04: the dash waits on it; /api/status 'loop')
                self.loop.append((t4-tick,t1-t0,t2-t1,t3-t2,t4-t3,len(samples),len(raw)))
                # Stops re-take 1 G every 2 s and driving learns forward: keep it across power cuts.
                if self.mount.dirty and time.monotonic()-self.mount_saved_at>=30:
                    self.mount.save();self.mount_saved_at=time.monotonic()
                self.error=None
            except Exception as exc:
                self.error=str(exc);self.bridge_errors+=1
                # A cancelled call closes the router socket (telemetry_bridge._call); the next one reopens it.
                if pending is not None:pending.cancel();pending=None
                await asyncio.sleep(.5)
            if prof:prof.disable()
            # SD transfers are only allowed with recording stopped. Drain live
            # samples in 25-sample batches so telemetry status requests leave
            # bandwidth for the card, without stopping sensor acquisition.
            if sd_active or pending is None:
                await asyncio.sleep(max(0,.25-(time.monotonic()-tick)) if sd_active else 0)
            else:
                await asyncio.sleep(0)

    async def start_on_boot(self):
        # Keep trying until the log is open (2026-12-05: one refused start at power-on left the
        # eMMC unrecorded for the whole drive, laps 52-58 at Tsukude, while video and LTE ran).
        # Stops only when it is open, auto_record is off, or someone stopped the log by hand.
        said=None
        while not self.recorder.file and self.config.auto_record and not self.stopped_by_hand:
            try:
                await start_log()
            except Exception as exc:
                self.recorder.error=getattr(exc,'detail',None) or str(exc)
                if self.recorder.error!=said:  # once per reason, for the journal (incident_monitor keeps it)
                    said=self.recorder.error;print(f'auto record: not started, retrying every {AUTO_START_RETRY_S:g} s: {said}',flush=True)
                await asyncio.sleep(AUTO_START_RETRY_S)
        if said and self.recorder.file:print(f'auto record: started {self.recorder.name}',flush=True)


runtime = Runtime()


def public_snapshot():
    status=runtime.status()
    safe={key:status[key] for key in ('device','version','demo','source','connected','age_ms','receive_hz','received')}
    safe['profile']=runtime.config.profile
    safe['sensors']=status['sensors']
    safe['logging']={key:status['logging'][key] for key in ('active','elapsed_s','rows')}
    sample=None
    if status['connected']:
        sample={key:runtime.sample[key] for key in ('schema','source','demo','seq','mcu_ms','host_utc')}
        sample['values']={key:runtime.sample['values'][key] for key in CHANNELS}
        sample['lap']=runtime.laps.values()
    return {'type':'telemetry','status':safe,'sample':sample,'_exported_monotonic':time.monotonic()}


async def export_public():
    while True:
        payload=public_snapshot()
        try:
            # The viewer can only read this directory. No passwords, LAN info, config or log paths.
            temp=PUBLIC_DIR/'telemetry.tmp'
            temp.write_text(json.dumps(payload,allow_nan=False))
            temp.replace(PUBLIC_DIR/'telemetry.json')
        except OSError:pass
        await asyncio.sleep(1)


@asynccontextmanager
async def lifespan(app):
    # Incomplete sessions remain downloadable and are explicitly marked after a restart.
    for path in LOGS.glob("*.csv.meta.json"):
        try:
            meta = json.loads(path.read_text(encoding="utf-8"))
            if meta.get("state") == "recording":
                meta["state"] = "interrupted"
                atomic_json(path, meta)
        except (ValueError, OSError):
            pass
    task = asyncio.create_task(runtime.collect())
    public_task=asyncio.create_task(export_public())
    runtime.podium_task=asyncio.create_task(runtime.podium.run())
    field_server=field_task=None
    if field.FIELD_PORT:
        # Phone course-walk screen on the LAN (field.py). Failing to bind must not stop the logger.
        try:
            field_server=field.make_server(runtime,ROOT)
            field_task=asyncio.create_task(field.serve(field_server))
        except Exception as exc:
            print(f'course-walk screen disabled: {exc}')
    yield
    if field_server:
        field_server.should_exit=True
        with suppress(Exception):await asyncio.wait_for(field_task,5)
    task.cancel()
    if runtime.clock_task:runtime.clock_task.cancel()
    public_task.cancel()
    runtime.podium_task.cancel()
    if runtime.auto_start_task:
        runtime.auto_start_task.cancel()
        with suppress(asyncio.CancelledError):await runtime.auto_start_task
    with suppress(asyncio.CancelledError):
        await runtime.podium_task
    with suppress(asyncio.CancelledError):
        await task
    with suppress(asyncio.CancelledError):
        await public_task
    runtime.recorder.stop()
    if runtime.mount.dirty:runtime.mount.save()


app = FastAPI(title="EcoLogger V2 / EcoCapture-Web", lifespan=lifespan)


def same_origin(origin, host):
    return urlparse(origin).netloc == host


@app.middleware("http")
async def local_requests(request: Request, call_next):
    if urlparse('//'+request.headers.get('host','')).hostname not in ('127.0.0.1','localhost','::1','testserver'):
        return JSONResponse({'detail':'USB管理画面はlocalhostで開いてください'},status_code=403)
    if request.method in {"POST", "DELETE", "PUT"}:
        origin = request.headers.get("origin")
        if origin and not same_origin(origin, request.headers.get("host")):
            return JSONResponse({"detail": "別のサイトからの操作は受け付けません"}, status_code=403)
        if request.headers.get("x-ecocapture") != "1":
            return JSONResponse({"detail": "操作ヘッダーが必要です"}, status_code=403)
        if int(request.headers.get("content-length", "0")) > 65536:
            return JSONResponse({"detail": "設定が大きすぎます"}, status_code=413)
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["Cache-Control"] = "no-store"
    response.headers["Content-Security-Policy"] = "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data: https://cyberjapandata.gsi.go.jp; connect-src 'self'; frame-ancestors http://127.0.0.1:6080 http://localhost:6080"
    return response


async def device_request(path,body=None):
    try:
        transport=httpx.AsyncHTTPTransport(uds='/run/ecocapture-admin/agent.sock')
        async with httpx.AsyncClient(transport=transport,base_url='http://agent',timeout=50) as client:
            response=await (client.get(path) if body is None else client.post(path,json=body))
            result=response.json()
        if response.status_code>=400:raise HTTPException(response.status_code,result.get('detail','UNO Qの処理に失敗しました'))
        return result
    except (httpx.HTTPError,ValueError):raise HTTPException(503,'UNO Q管理サービスに接続できません')


@app.get('/api/device/system')
async def device_system():return await device_request('/system')


@app.get('/api/device/wifi')
async def device_wifi():return await device_request('/wifi')


@app.post('/api/device/wifi/scan')
async def device_scan():return await device_request('/wifi/scan',{})


@app.post('/api/device/wifi/connect')
async def device_connect(request:Request):
    return await device_request('/wifi/connect',await request.json())


@app.post('/api/device/wifi/disconnect')
async def device_disconnect():return await device_request('/wifi/disconnect',{})


@app.get('/api/device/sharing')
async def device_sharing():return await device_request('/sharing')


@app.post('/api/device/sharing')
async def device_share_set(request:Request):return await device_request('/sharing',await request.json())


@app.get("/api/status")
def status():
    return runtime.status()


@app.get('/api/podium')
def podium_config():
    return {'config':runtime.podium.store.public(),'status':runtime.podium.status(),
            'channels':[{'name':n,'label':label,'unit':unit} for n,(label,unit) in CHANNELS.items()]+
                       [{'name':s.name,'label':s.name,'unit':s.unit} for s in runtime.config.signals if s.name not in CHANNELS]}


@app.get('/api/podium/events')
def podium_events():
    # Link switches and first frames (for measuring the Wi-Fi -> LTE pause). No keys or payloads.
    return runtime.podium.events()


@app.post('/api/podium')
async def save_podium(request:Request):
    if runtime.podium_checking:raise HTTPException(409,'LTEの点検完了後に保存してください。')
    try:
        body=await request.json()
        if not isinstance(body,dict):raise ValueError()
        runtime.podium.store.update(body,[*CHANNELS,*(s.name for s in runtime.config.signals)])
    except (ValueError,TypeError):
        # Pydantic's default error payload echoes input (including the APN password).
        raise HTTPException(400,'設定を確認してください。送信ONには中継サーバーのURLが必要です。LTEではさらにSIM・アンテナ確認とAPNが必要です。Podiumへ直接送る設定はできません。')
    except OSError:raise HTTPException(507,'LTE設定を保存できませんでした。')
    if runtime.podium_task:
        runtime.podium_task.cancel()
        with suppress(asyncio.CancelledError):await runtime.podium_task
        runtime.podium_task=asyncio.create_task(runtime.podium.run())
    return podium_config()


@app.post('/api/podium/drop')
def drop_podium():
    # Ends the running relay session once, as a dead link would, to try the reconnect without
    # driving to a cell change (2026-12-03). Only while streaming; nothing is stored.
    if runtime.podium.state.get('state')!='streaming':raise HTTPException(409,'送信中だけ使えます。')
    runtime.podium.drop_requested=True
    return {'drop_requested':True,'link':runtime.podium.active_link}


@app.post('/api/podium/check')
async def check_podium(watchdog:bool=False):
    if runtime.podium_checking or runtime.podium.store.config.enabled or runtime.sd.status.get('active'):
        raise HTTPException(409,'LTE送信とSD操作を止めてから点検してください。')
    if not runtime.bridge:raise HTTPException(503,'MCU通信を待っています。')
    from sim7070 import SIM7070
    runtime.podium_checking=True
    modem=SIM7070(runtime.bridge)
    report={'at':False,'rf_off':False,'flow_control':False,'tcp_commands':False,'power_off':False}
    try:
        await modem.uart.power(True);await asyncio.sleep(3)
        await modem.command('AT');report['at']=True
        await modem.command('AT+CFUN=0');report['rf_off']=True
        await modem.command('ATE0')
        await modem.command('AT+IFC=2,2');report['flow_control']=True
        identity=await modem.command('AT+GMM')
        report['model']='SIM7070' if b'SIM7070' in identity else '未確認'
        capabilities=await modem.command('AT+CLAC',15)
        report['tcp_commands']=True if all(command in capabilities for command in (b'+CAOPEN',b'+CASEND',b'+CARECV')) else None
        report['capability_names']=[c.decode() for c in (b'+CAOPEN',b'+CASEND',b'+CARECV',b'+CIPSTART',b'+CIPSEND') if c in capabilities]
        report['message']='UARTを確認しました。TCP通信はSIM・LTEアンテナ接続後に確認してください。'
        report['uart_queries']=0
        for _ in range(20):
            await modem.command('AT+CSQ');report['uart_queries']+=1
        if watchdog:
            # Ordinary sensor/SD status polling must not keep LTE powered forever.
            await asyncio.sleep(21)
            state=json.loads(await runtime.bridge.call('logger.lter'))
            report['watchdog_power_off']=state['power']==0
    except Exception:
        report['message']='LTEの点検に失敗しました。配線・電源またはファームを確認してください。'
    finally:
        try:
            await modem.close();await asyncio.sleep(.1)
            state=json.loads(await runtime.bridge.call('logger.lter'))
            report.update(power_off=state['power']==0,uart_overflows=state['overflows'],uart_rx_bytes=state['rx_bytes'],uart_tx_bytes=state['tx_bytes'])
        except Exception:report['power_off']=False
        runtime.podium_checking=False
    return report


@app.get("/api/telemetry")
async def telemetry():
    return Response(runtime.telemetry_text(), media_type="application/json")


@app.get("/api/debug/profile")
async def debug_profile(request: Request, seconds: float = 10):
    """Profiles the collect loop for a few seconds (this machine only) and answers the top functions."""
    # 8080 is published on the UNO Q's loopback only; the client seen here is docker's gateway
    if urlparse('//'+request.headers.get('host','')).hostname not in ('127.0.0.1','localhost','::1','testserver'):
        raise HTTPException(403, "local only")
    import cProfile, pstats, io
    runtime.profiler=cProfile.Profile();runtime.profile_until=time.monotonic()+min(max(seconds,1),30)
    await asyncio.sleep(runtime.profile_until-time.monotonic()+0.5)
    out=io.StringIO();stats=pstats.Stats(runtime.profiler,stream=out);stats.sort_stats('cumulative').print_stats(45)
    stats.sort_stats('tottime').print_stats(30)
    runtime.profiler=None
    return JSONResponse({"text":out.getvalue()})


@app.get("/api/config")
def config():
    return runtime.config.model_dump()


@app.post("/api/config")
async def save_config(value: Configuration):
    if runtime.recorder.file:
        raise HTTPException(409, "設定を保存する前に記録を停止してください")
    if runtime.bridge:
        await runtime.bridge.command("C"+str(value.can_bitrate))
    atomic_json(CONFIG_PATH, value.model_dump())
    runtime.config = value
    runtime.config_error = None
    return {"config": value.model_dump(), "applied_to_can": runtime.bridge is not None, "message": "設定を保存しました。CAN1は受信と、本番機（Ver.2）からのOBDの読み出し問い合わせだけ、CAN2はセンサーハブ受信で動作します。"}


@app.get("/api/can/channels")
def channels():
    return {"signals": [s.model_dump() for s in runtime.config.signals], "hardware_connected": bool(sum(runtime.hardware.get("can_counts",[]))), "applied": runtime.bridge is not None}


@app.get('/api/can/ncec')
def ncec_preset():
    from ncec import preset
    return preset()


@app.post('/api/can/ncec/decode')
async def ncec_decode(request: Request):
    from ncec import decode_text
    body = await request.json()
    if not isinstance(body, dict) or not isinstance(body.get('text'), str) or len(body['text']) > 50000:
        raise HTTPException(400, 'CANテキストを確認してください')
    try:
        return decode_text(body['text'])
    except ValueError as exc:
        raise HTTPException(400, str(exc))


@app.get('/api/lap')
def lap_status():
    return runtime.laps.public()


@app.post('/api/lap')
async def save_lap(request:Request):
    try:
        body=await request.json()
        if not isinstance(body,dict):raise ValueError()
        runtime.laps.configure(LapLine.model_validate({**runtime.laps.line.model_dump(),**body}))
    except (ValueError,TypeError):raise HTTPException(400,'ラップ設定を確認してください。')
    except OSError:raise HTTPException(507,'ラップ設定を保存できませんでした。')
    return runtime.laps.public()


@app.get('/api/lap/code')
def lap_code():
    """The lines as a QR code for the Android loggers (lap.line_code)."""
    line = runtime.laps.line
    if not line.enabled:
        raise HTTPException(409, 'コントロールラインが未登録です')
    return line_qr(line)


@app.post('/api/lap/here')
async def lap_here(request:Request):
    body=await request.json() if int(request.headers.get('content-length','0')) else {}
    if not runtime.status()['connected']:raise HTTPException(409,'MCUからの受信を待っています。')
    body=body if isinstance(body,dict) else {}
    if body.get('target','control') not in ('control','start','goal'):raise HTTPException(400,'ラインの種類を確認してください。')
    try:runtime.laps.set_here(runtime.sample,body.get('width_m'),body.get('target','control'))
    except ValueError:raise HTTPException(409,'GNSSが測位していません。屋外で測位してから登録してください。')
    except OSError:raise HTTPException(507,'ラップ設定を保存できませんでした。')
    return runtime.laps.public()


@app.post('/api/lap/reset')
async def lap_reset():
    try:runtime.laps.reset()
    except OSError:raise HTTPException(507,'ラップ記録を消去できませんでした。')
    return runtime.laps.public()


@app.get('/api/imu/mount')
def imu_mount_status():
    """The mounting calibration (imu_mount.py). The same JSON is what sd_decode.py --mount takes."""
    return runtime.mount.public()


@app.post('/api/imu/mount/level')
async def imu_mount_level():
    if not runtime.status()['connected']:raise HTTPException(409,'MCUからの受信を待っています。')
    if not runtime.mount.level_now():raise HTTPException(409,'揺れています。車を止めて2秒ほど待ってから押してください。')
    if runtime.mount.error:raise HTTPException(507,runtime.mount.error)
    runtime.mount_saved_at=time.monotonic()
    return runtime.mount.public()


@app.post('/api/imu/mount/reset')
async def imu_mount_reset():
    """Forget 1 G and forward: taken again automatically at the next stop and while driving."""
    runtime.mount.clear()
    if runtime.mount.error:raise HTTPException(507,runtime.mount.error)
    runtime.mount_saved_at=time.monotonic()
    return runtime.mount.public()


@app.get('/api/field/link')
async def field_link():
    """URLs (with the key) and a QR code that open the phone course-walk screen (field.py)."""
    import segno
    token=field.load_token(ROOT)
    try:addresses=(await device_request('/wifi')).get('addresses',[])
    except HTTPException:addresses=[]
    urls=field.field_urls(token,addresses)
    # Android browsers often cannot resolve uno-q.local (two phones failed on 2026-10-22), so the
    # QR carries the numeric address whenever the Wi-Fi has one; the name stays listed for iPhone/PC.
    qr_url=urls[1] if addresses else urls[0]
    svg=segno.make(qr_url,error='m').svg_inline(scale=5,border=4,dark='#000',light='#fff')
    return {'enabled':bool(field.FIELD_PORT),'urls':urls,'qr_url':qr_url,'svg':svg,'addresses':addresses}


@app.get("/api/channels")
def all_channels():
    return [{"name": key, "label": label, "unit": unit} for key, (label, unit) in CHANNELS.items()]


async def start_sd():
    """Start SD logging next to the eMMC CSV. Returns a warning, or None when SD is recording."""
    if not runtime.hardware.get('sd_mounted'):
        return 'SDカードが認識されていません。本体（eMMC）にだけ記録しています。電源を入れ直すとSDも記録します。'
    if runtime.hardware.get('sd_errors',0):
        return 'SD異常が残っています。本体（eMMC）にだけ記録しています。カードを確認して電源を入れ直してください。'
    try:
        before=json.loads(await runtime.bridge.call('logger.status'))
        if runtime.record_sd_first is None:
            runtime.record_sd_first=before.get('sd_file',0)+(0 if before.get('sd_logging') else 1)
        result=await runtime.bridge.command("LOG1")
        if result!='recording':raise RuntimeError('SD start rejected')
        for _ in range(50):
            state=json.loads(await runtime.bridge.call('logger.status'))
            if state.get('sd_logging'):break
            await asyncio.sleep(.1)
        else:raise RuntimeError('SD start not confirmed')
    except Exception:
        runtime.record_sd_first=None
        with suppress(Exception):await runtime.bridge.command('LOG0')
        return 'SD記録の開始を確認できませんでした。本体（eMMC）にだけ記録しています。'
    return None


@app.post("/api/log/start")
async def start_log():
    async with runtime.record_lock:
        if runtime.sd.status.get("active"):raise HTTPException(409,"SD操作完了後に記録を開始してください")
        if not runtime.status()["connected"]:
            raise HTTPException(409, "MCUからの受信を確認してから記録を開始してください")
        # eMMC always records; a missing or failing SD card is only a warning.
        runtime.recorder.start(runtime.config, runtime.mount.state())
        if runtime.bridge and not runtime.hardware.get('sd_logging'):
            runtime.sd_note=await start_sd()
        return runtime.status()["logging"]


runtime.remote.actions['log_start'] = start_log
runtime.remote.actions['reboot'] = runtime.reboot


@app.post("/api/device/reboot")
async def device_reboot():
    """The PC's EcoLogger over USB or tethering (SP-7-4): the same as the LTE command `reboot`."""
    reason = standing_refusal(runtime.speed_now(), 'a reboot')
    if reason:
        raise HTTPException(409, reason)
    await runtime.reboot()
    return {'rebooting_in_s': REBOOT_DELAY_S}


@app.post("/api/log/stop")
async def stop_log():
    async with runtime.record_lock:
        runtime.auto_started=True;runtime.stopped_by_hand=True
        state={}
        if runtime.bridge and runtime.record_sd_first is None and not runtime.hardware.get('sd_logging'):
            # SD never started for this recording: closing the eMMC CSV must not wait on it.
            with suppress(Exception):await runtime.bridge.command("LOG0")
        elif runtime.bridge:
            try:
                result=await runtime.bridge.command("LOG0")
                state=json.loads(await runtime.bridge.call('logger.status'))
                if result!='stopped' or state.get('sd_logging'):
                    raise RuntimeError('SD stop not confirmed')
            except Exception:
                raise HTTPException(503,'SD保存の完了を確認できません。電源を切らず再度停止してください。')
        runtime.recorder.stop()
        runtime.sd_note=None
        if runtime.bridge and state.get('sd_errors',0):
            runtime.record_sd_first=None
            runtime.sd.status={'active':False,'error':'SD異常を検出しました。本体の予備記録を保存しました。SDを確認して電源を入れ直してください。'}
            raise HTTPException(503,runtime.sd.status['error'])
        if runtime.bridge and runtime.record_sd_first is not None:
            runtime.sd.status={'active':True,'operation':'timestamp','error':None}
            try:
                first=runtime.record_sd_first;last=state['sd_file']
                stamped=await stamp_logs(runtime.bridge,first,last,
                    datetime.fromisoformat(runtime.recorder.started),datetime.now(timezone.utc),
                    ROOT/'sd-journals'/(runtime.recorder.name+'.timestamps.jsonl'))
                meta_path=LOGS/(runtime.recorder.name+'.meta.json')
                meta=json.loads(meta_path.read_text());meta['sd_files']=[f'EL{i:06}.BIN' for i in stamped]
                meta['sd_timestamp_timezone']='Asia/Tokyo';atomic_json(meta_path,meta)
                runtime.record_sd_first=None
            except Exception:
                runtime.sd.status['error']='記録は停止済みですが、SDの日時設定を確認できませんでした。'
                raise HTTPException(503,runtime.sd.status['error'])
            finally:
                runtime.sd.status['active']=False
        return runtime.recorder.status()


def log_path(name):
    if not re.fullmatch(r"(?:DEMO|LOG)_[0-9]{8}T[0-9]{6}Z_[0-9a-f]{8}\.csv", name):
        raise HTTPException(400, "不正なファイル名です")
    path = LOGS / name
    if not path.is_file() or path.is_symlink():
        raise HTTPException(404, "ログが見つかりません")
    return path


@app.get("/api/logs")
def list_logs():
    result = []
    for path in sorted(LOGS.glob("*.csv"), reverse=True):
        stat = path.stat()
        mark = path.with_name(path.name + ".ok")
        collected = mark.is_file() and mark.read_text(encoding="utf-8", errors="replace").split()[:1] == [str(stat.st_size)]
        result.append({"name": path.name, "size": stat.st_size, "modified_utc": datetime.fromtimestamp(stat.st_mtime, timezone.utc).isoformat(),
                       "active": runtime.recorder.file is not None and path.name == runtime.recorder.name, "demo": path.name.startswith("DEMO_"),
                       "collected": collected})
    return result


@app.get("/api/logs/{name}/download")
def download(name: str):
    path = log_path(name)
    if runtime.recorder.file and runtime.recorder.name == name:
        raise HTTPException(409, "記録停止後にダウンロードしてください")
    return FileResponse(path, media_type="text/csv", filename=name)


@app.get("/api/logs/{name}/metadata")
def metadata(name: str):
    path = log_path(name).with_suffix(".csv.meta.json")
    return FileResponse(path, media_type="application/json", filename=path.name)


@app.delete("/api/logs/{name}")
async def delete_log(name: str):
    path = log_path(name)
    if runtime.recorder.file and name == runtime.recorder.name:
        raise HTTPException(409, "記録中のログは削除できません")
    runtime.recorder.delete_log(path)  # with its metadata, CAN log and SD journal
    return {"deleted": name}


class Collected(BaseModel):
    sha256: str
    can_sha256: str | None = None


def file_sha256(path):
    h = hashlib.sha256()
    with path.open('rb') as f:
        while chunk := f.read(8 << 20):
            h.update(chunk)
    return h.hexdigest()


@app.post("/api/logs/{name}/collected")
async def log_collected(name: str, body: Collected):
    """Collect-Logs.cmd copied this log: mark it collected (LOG_….csv.ok) when the copy matches, so it is
    deleted first when space is low (video_store.py). The CAN log must match too when there is one."""
    path = log_path(name)
    if runtime.recorder.file and name == runtime.recorder.name:
        raise HTTPException(409, "記録中のログには印を付けられません")
    can = path.with_name(path.name + ".can.jsonl")
    got, got_can = await asyncio.to_thread(lambda: (file_sha256(path), file_sha256(can) if can.is_file() else None))
    if got != body.sha256.lower() or got_can != (body.can_sha256.lower() if body.can_sha256 else None):
        raise HTTPException(409, "PCの写しと中身が違います")
    size, can_size = path.stat().st_size, can.stat().st_size if can.is_file() else 0
    utc = datetime.now(timezone.utc).strftime('%Y-%m-%dT%H:%M:%SZ')
    temp = path.with_name(path.name + ".ok.tmp")
    temp.write_text(f"{size} {got} {can_size} {got_can or '-'} {utc}\n", encoding="utf-8")
    temp.replace(path.with_name(path.name + ".ok"))
    return {"collected": name, "size": size}


@app.get("/api/telemetry/next")
async def telemetry_next(after: int = -1):
    """The telemetry as soon as a sample newer than status.received == after has come in (at most
    0.5 s of waiting). The dash read /api/telemetry 10 times a second, 50 ms late on average (2026-12-04)."""
    if runtime.received <= after:
        with suppress(asyncio.TimeoutError):
            await asyncio.wait_for(runtime.new_samples.wait(), 0.5)
    return Response(runtime.telemetry_text(), media_type="application/json")


@app.websocket("/ws")
async def websocket(ws: WebSocket):
    if urlparse('//'+ws.headers.get('host','')).hostname not in ('127.0.0.1','localhost','::1','testserver'):
        await ws.close(code=1008)
        return
    origin = ws.headers.get("origin")
    if origin and not same_origin(origin, ws.headers.get("host")):
        await ws.close(code=1008)
        return
    await ws.accept()
    try:
        while True:
            await asyncio.wait_for(ws.send_text(runtime.websocket_frame()), timeout=2)
            await asyncio.sleep(0.1)
    except (WebSocketDisconnect, RuntimeError, asyncio.TimeoutError, OSError):
        pass




@app.post('/api/logs/{name}/sd')
async def copy_to_sd(name:str):
    path=log_path(name)
    if runtime.recorder.file:raise HTTPException(409,'記録を停止してからSDへコピーしてください')
    if not runtime.bridge:raise HTTPException(503,'MCU接続待ちです')
    try:runtime.sd.start(path,runtime.bridge)
    except RuntimeError as exc:raise HTTPException(409,str(exc))
    return runtime.sd.status

@app.get('/api/logs/{name}/can')
async def raw_can_log(name:str):
    path=log_path(name)
    if runtime.recorder.name==name and runtime.recorder.file:raise HTTPException(409,'記録停止後にダウンロードしてください')
    target=path.with_name(path.name+'.can.jsonl')
    if not target.exists():raise HTTPException(404,'CAN生ログがありません')
    return FileResponse(target,media_type='application/x-ndjson',filename=target.name)

@app.get('/api/sd/logs')
async def sd_logs():
    if not runtime.bridge:raise HTTPException(503,'MCU接続待ちです')
    if runtime.sd.status.get('active'):raise HTTPException(409,'SD操作中です')
    if runtime.hardware.get('sd_logging'):
        raise HTTPException(409,'記録停止後にSDログ一覧を取得してください')
    # Share one scan between the native UI, web UI and downloads. Repeated
    # timed-out UI requests must not queue hundreds of duplicate MCU commands.
    key=(runtime.resets,runtime.hardware.get('sd_file'),runtime.hardware.get('sd_bytes'))
    async def scan():
        files=[]
        while True:
            if runtime.hardware.get('sd_logging'):
                raise HTTPException(409,'記録停止後にSDログ一覧を取得してください')
            page=json.loads(await runtime.bridge.command('FILES'+str(len(files))))
            files.extend(page)
            if len(page)<16:return files
    try:
        task=runtime.sd_files_task
        if task is None or (task.done() and (task.cancelled() or task.exception() is not None or runtime.sd_files_key!=key)):
            task=runtime.sd_files_task=asyncio.create_task(scan())
            runtime.sd_files_key=key
        files=await asyncio.shield(task)
        return files
    except (ValueError,OSError,RuntimeError) as exc:raise HTTPException(503,str(exc))

@app.get('/api/sd/logs/{index}/download')
async def sd_download(index:int):
    from fastapi.responses import StreamingResponse
    if runtime.recorder.file or runtime.hardware.get('sd_logging'):raise HTTPException(409,'記録停止後にSDログをダウンロードしてください')
    if runtime.sd.status.get('active'):raise HTTPException(409,'SD操作中です')
    files=await sd_logs();entry=next((x for x in files if x['index']==index),None)
    if not entry:raise HTTPException(404,'SDログが見つかりません')
    # Only expose ELB2 contiguous preallocated logger files from the FAT directory.
    boot=bytes.fromhex((await runtime.bridge.sector(0))[5:]);import struct
    part,size=struct.unpack_from('<II',boot,454)
    bpb=bytes.fromhex((await runtime.bridge.sector(part))[5:])
    base=part+struct.unpack_from('<H',bpb,14)[0]+bpb[16]*struct.unpack_from('<I',bpb,36)[0]
    start=base+(entry['cluster']-2)*bpb[13]
    count=(entry['size']+511)//512
    if entry['cluster']<2 or start<base or start+count>part+size or entry['size']>4*1024*1024:raise HTTPException(400,'SDログの範囲が不正です')
    runtime.sd.status={'active':True,'operation':'read','name':f'EL{index:06}.BIN','read_sectors':0,'error':None}
    async def blocks():
        try:
            for n in range(count):
                result=await runtime.bridge.sector(start+n)
                if not result.startswith('data:'):raise OSError(result)
                runtime.sd.status['read_sectors']=n+1
                yield bytes.fromhex(result[5:])[:min(512,entry['size']-n*512)]
        except Exception as exc:
            runtime.sd.status['error']=str(exc) or type(exc).__name__
            raise
        finally:runtime.sd.status['active']=False
    return StreamingResponse(blocks(),media_type='application/octet-stream',headers={'Content-Disposition':f'attachment; filename="EL{index:06}.BIN"','Content-Length':str(entry['size'])})

@app.get('/api/sd/logs/{index}/summary')
async def sd_summary(index:int):
    import io,struct,math
    from sd_decode import records
    response=await sd_download(index)
    raw=bytearray()
    async for block in response.body_iterator:raw.extend(block)
    count=0;imu=0;can=0;first=None;last=None;elapsed=0;track=[];speeds=[];distance=0.0
    try:
        for kind,stamp,data in records(io.BytesIO(raw)):
            count+=1
            if first is None:first=stamp
            if last is not None:elapsed+=(stamp-last)%2**32 if (stamp-last)%2**32<60000 else 0
            last=stamp
            if kind==1:imu+=1
            if kind==3:can+=1
            if kind!=2:continue
            if len(data)!=92:raise ValueError('Invalid GNSS record')
            if data[20]<3 or not data[21]&1:continue
            lon=struct.unpack_from('<i',data,24)[0]*1e-7;lat=struct.unpack_from('<i',data,28)[0]*1e-7
            speeds.append(max(0,struct.unpack_from('<i',data,60)[0]*.0036))
            if track:
                a,b=track[-1];dy=math.radians(lat-a);dx=math.radians(lon-b)
                h=math.sin(dy/2)**2+math.cos(math.radians(a))*math.cos(math.radians(lat))*math.sin(dx/2)**2
                distance+=6371*2*math.asin(min(1,math.sqrt(h)))
            track.append([lat,lon])
    except ValueError as exc:raise HTTPException(422,str(exc))
    return {'records':count,'imu':imu,'can':can,'seconds':elapsed/1000,'max_speed':max(speeds,default=0),
            'average_speed':sum(speeds)/len(speeds) if speeds else 0,'distance_km':distance,
            'track':[[lon,lat] for lat,lon in track[::max(1,(len(track)+1999)//2000)]]}

@app.get('/api/sd/decoder')
def sd_decoder():
    """sd_decode.py with imu_mount.py, which it needs for the car-axis accelerations."""
    import io,zipfile
    from fastapi.responses import Response
    buffer=io.BytesIO()
    with zipfile.ZipFile(buffer,'w',zipfile.ZIP_DEFLATED) as archive:
        for name in ('sd_decode.py','imu_mount.py'):archive.write(Path(__file__).parent/name,name)
    return Response(buffer.getvalue(),media_type='application/zip',headers={'Content-Disposition':'attachment; filename="sd_decode.zip"'})

app.mount("/", StaticFiles(directory=Path(__file__).parent / "web", html=True), name="web")
