"""Commands from the pit over LTE (2026-11-06, for SUGO): fix the lap count, start a lap or the
recording that did not start, or just ask how the logger is doing.

They ride the relay's existing `logger.config` message (pit -> loggers only, passed through as
is), so the relay server needs no change. The relay lets anyone who knows the room connect, even
as a logger, so every command is signed: HMAC-SHA256 over id|t|op|arg with a secret that never
travels (`private/remote_command.json`, put there over USB/ssh by tools/remote_command). A command
id is used once (remembered across restarts), and when the GNSS time is known a command more than
COMMAND_WINDOW_MS away from it is refused, so a captured command cannot be played again later.

    pit:    {"type":"logger.config","data":{"command":{"id":..,"t":<unix ms>,"op":..,"arg":..,"sig":..}}}
    logger: {"type":"logger.config","data":{"command_result":{"id":..,"op":..,"ok":..,"message":..,"status":{..}}}}

Only the operations below exist; nothing runs a shell, and the only settings they change are
the lap lines (2026-11-13, SPEC.md 7-5): `course_select` takes the name of a course file put on
the logger beforehand (setups/courses/<name>.json under the data folder, the same form as
tools/setups/courses/), `line_set` takes the lines themselves in the form of lap.json's line.
Neither stops the recording and neither is refused while the car is moving: asking the person to
confirm is the sending screen's job. The lap.json from before the change is kept once
(lap.json.bak-remote), the running lap is dropped so that laps count from the next pass of the new
line, and the answer carries `line`, read back from lap.json. `course_list` changes nothing: it
answers with the names of the course files on the logger (`courses`, with `titles` for people) and the line now (`line`, or
null when there is none), so that a phone in the pit can offer the choice (2026-11-14).

`dash_demo` (2026-12-05) asks the driver's screen for the parked demo (RaceCapture-UNOQ/dash_demo.py: laps
really driven, played on the dash): arg {"on": true} or {"on": false}. Switching it on is refused unless the
car stands (a live speed under DEMO_MAX_KMH); it goes off by itself as soon as the car moves (watch_speed),
and with a restart. It only puts `dash_demo` in the status that the dash reads: nothing is recorded or
changed, and the dash shows the real screen again whenever the car moves or a warning comes on.

`reboot` (2026-12-14, SP-7-4, SPEC.md M-3) restarts Linux, for when it booted without finding the dock (no DASH,
camera or microphone until a reboot with the dock connected: dock.py). The status says `dock`. Refused unless the
car is seen standing (as dash_demo), since the DASH and the eMMC recording and LTE stop for about a minute (the
STM32's SD goes on). The answer goes out first; the reboot follows REBOOT_DELAY_S later (server.py).
"""
import hashlib
import hmac
import json
import os
import re
from pathlib import Path

OPS = ('status', 'lap_reset', 'lap_count', 'lap_start', 'log_start', 'course_select', 'line_set', 'course_list', 'dash_demo',
       'reboot')
LINE_OPS = ('course_select', 'line_set')
COMMAND_WINDOW_MS = 10 * 60 * 1000
SEEN_KEEP = 500
ID_RE = re.compile(r'^[0-9a-f]{8,64}$')
NAME_RE = re.compile(r'^[a-z0-9][a-z0-9_-]{0,31}$')  # a course name: nothing that could leave the folder
PREVIOUS_LAP = 'lap.json.bak-remote'
DEMO_MAX_KMH = 5.0  # as dash_demo.py: the car stands under this
REBOOT_DELAY_S = 3  # the answer to `reboot` goes out over LTE before Linux goes down


class Refused(ValueError):
    """A command that cannot run; `extra` goes into the answer next to the message."""
    def __init__(self, message, **extra):
        super().__init__(message)
        self.extra = extra


def payload(command_id, t, op, arg):
    return f'{command_id}|{t}|{op}|{json.dumps(arg, separators=(",", ":"), sort_keys=True)}'.encode()


def log_error_code(text):
    """Why the eMMC is not recording, short for the LTE reply (send_json escapes Japanese 6x).
    The phone (home.html) and the PC (remote_command_pc.py) say it in words."""
    if not text:
        return None
    for code, mark in (('storage', '空き容量'), ('mcu', 'MCU'), ('sd', 'SD')):
        if mark in text:
            return code
    return text[:40]


def standing_refusal(speed, what):
    """Why `what` cannot be done now (the car not seen standing), or None. speed: km/h or None."""
    if speed is None:
        return f'the speed is not known: {what} needs the car to be seen standing'
    if speed >= DEMO_MAX_KMH:
        return f'the car is moving ({speed:.0f} km/h): {what} is only for a standing car'
    return None


def sign(secret, command_id, t, op, arg=None):
    return hmac.new(bytes.fromhex(secret), payload(command_id, t, op, arg), hashlib.sha256).hexdigest()


def write_private(path, data):
    path.parent.mkdir(mode=0o700, exist_ok=True)
    temp = path.with_suffix('.tmp')
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
        json.dump(data, stream)
        stream.flush()
        os.fsync(stream.fileno())
    temp.replace(path)


class RemoteCommands:
    def __init__(self, root, runtime, gnss_ms=None, speed=None):
        private = Path(root) / 'private'
        self.secret_path = private / 'remote_command.json'
        self.seen_path = private / 'remote_command_seen.json'
        self.courses = Path(root) / 'setups' / 'courses'
        self.changed = False  # whether the last line command changed anything
        self.runtime = runtime
        self.gnss_ms = gnss_ms or (lambda: None)  # GNSS UTC now (ms) or None
        self.speed = speed or (lambda: None)  # km/h now (GNSS, else the car's) or None
        self.dash_demo = False  # the parked demo asked for (dash_demo); not kept across a restart
        self.actions = {}  # 'log_start' -> async function, filled in by server.py
        try:
            self.seen = json.loads(self.seen_path.read_text(encoding='utf-8'))
        except (OSError, ValueError):
            self.seen = []

    def secret(self):
        """Read every time, so a secret put in place over USB works without a restart."""
        try:
            secret = json.loads(self.secret_path.read_text(encoding='utf-8')).get('secret', '')
            bytes.fromhex(secret)
            return secret if len(secret) >= 32 else None
        except (OSError, ValueError, AttributeError):
            return None

    def refuse(self, command):
        """Why this command must not run, or None."""
        if not isinstance(command, dict):
            return 'bad command'
        command_id, t, op, sig = command.get('id'), command.get('t'), command.get('op'), command.get('sig')
        if not isinstance(command_id, str) or not ID_RE.match(command_id) or type(t) is not int or not isinstance(sig, str):
            return 'bad command'
        if op not in OPS:
            return f'unknown op {op}'
        secret = self.secret()
        if secret is None:
            return 'no secret on the logger'
        if not hmac.compare_digest(sign(secret, command_id, t, op, command.get('arg')), sig):
            return 'bad signature'
        if command_id in self.seen:
            return 'already used'
        now = self.gnss_ms()
        if now is not None and abs(now - t) > COMMAND_WINDOW_MS:
            return 'too old or from the future'
        return None

    def remember(self, command_id):
        self.seen = (self.seen + [command_id])[-SEEN_KEEP:]
        try:
            write_private(self.seen_path, self.seen)
        except OSError:
            pass  # still refused for the rest of this run

    def status(self):
        runtime = self.runtime
        state = runtime.status()
        logging = state.get('logging') or {}
        laps = runtime.laps
        values = laps.values()
        return {
            'logging': bool(logging.get('active')), 'log_s': round(logging.get('elapsed_s') or 0),
            'log_error': None if logging.get('active') else log_error_code(logging.get('error')),
            'hz': state.get('receive_hz'), 'gnss': self.gnss_ms() is not None,
            'sd': bool((state.get('hardware') or {}).get('sd_logging')), 'demo': self.dash_demo,
            'dock': state.get('dock'),  # 'ok', 'checking' or 'missing' (dock.py); None from a runtime without it
            'video': bool((state.get('video') or {}).get('recording')),
            # minutes that can still be recorded before anything not collected yet goes (video_store.record_minutes)
            'rec_min': (state.get('video') or {}).get('record_min'),
            'held_min': (state.get('video') or {}).get('held_min'),  # minutes of video on the device now (SP-34)
            'lap': {'enabled': laps.line.enabled, 'count': values.get('LapCount'), 'current': values.get('CurrentLap'),
                    'running': laps.state.get('lap_start_ms') is not None, 'finished': bool(laps.state.get('finished')),
                    'race_min': None if values.get('RaceTime') is None else round(values['RaceTime'], 1)},
        }

    async def run(self, command):
        command_id = command.get('id') if isinstance(command, dict) else None
        op = command.get('op') if isinstance(command, dict) else None
        reason = self.refuse(command)
        if reason:
            return {'id': command_id, 'op': op, 'ok': False, 'message': reason}
        self.remember(command_id)
        extra = {}
        try:
            message = await self.execute(op, command.get('arg'))
            ok = True
        except Exception as exc:  # noqa: BLE001  the pit gets the reason, the logger carries on
            ok, message = False, str(getattr(exc, 'detail', None) or exc) or type(exc).__name__
            extra = getattr(exc, 'extra', None) or {}
        if ok and op in LINE_OPS:
            try:
                extra = {'line': self.line_summary()}
            except Exception:  # noqa: BLE001
                ok, message = False, 'line set, but it could not be read back'
        if ok and op == 'course_list':
            self.changed = False
            try:
                line = self.line_summary() if self.runtime.laps.line.enabled else None
            except Exception:  # noqa: BLE001  no lap.json yet: there is no line
                line = None
            extra = {'courses': self.course_names(), 'titles': self.course_titles(), 'line': line}
        result = {'id': command_id, 'op': op, 'ok': ok, 'message': message, **extra}
        try:
            result['status'] = self.status()
        except Exception:  # noqa: BLE001
            pass
        return result

    async def execute(self, op, arg):
        laps = self.runtime.laps
        if op in ('status', 'course_list'):
            return 'ok'
        if op == 'lap_reset':
            laps.reset()
            return 'laps reset to 0'
        if op == 'lap_count':
            if type(arg) is not int or not 0 <= arg <= 999:
                raise ValueError('lap count must be 0-999')
            laps.set_count(arg)
            return f'lap count set to {arg}'
        if op == 'lap_start':
            laps.start_now()
            return 'lap started now'
        if op == 'log_start':
            action = self.actions.get('log_start')
            if action is None:
                raise RuntimeError('log_start not available')
            if (self.runtime.status().get('logging') or {}).get('active'):
                return 'already logging'
            await action()
            return 'logging started'
        if op == 'course_select':
            name = arg.get('name') if isinstance(arg, dict) and len(arg) == 1 else None  # the name and nothing else
            self.change_line(self.course_line(name))
            return f'course {name} set' if self.changed else f'course {name} was already set'
        if op == 'line_set':
            self.change_line(self.typed_line(arg))
            return 'line set' if self.changed else 'line was already set'
        if op == 'dash_demo':
            on = arg.get('on') if isinstance(arg, dict) and len(arg) == 1 else None
            if type(on) is not bool:
                raise Refused('bad dash_demo: {"on": true} or {"on": false}')
            if on:
                reason = standing_refusal(self.speed(), 'the demo')
                if reason:
                    raise Refused(reason)
            self.dash_demo = on
            return 'demo on' if on else 'demo off'
        if op == 'reboot':
            reason = standing_refusal(self.speed(), 'a reboot')
            if reason:
                raise Refused(reason)
            action = self.actions.get('reboot')
            if action is None:
                raise RuntimeError('reboot not available')
            await action()
            return f'rebooting in {REBOOT_DELAY_S} s'
        raise ValueError(f'unknown op {op}')

    def watch_speed(self):
        """Called with each new batch: the car moving switches the parked demo off (so stopping again
        later does not bring it back by itself)."""
        if self.dash_demo:
            speed = self.speed()
            if speed is not None and speed >= DEMO_MAX_KMH:
                self.dash_demo = False

    # ---- the lap lines (course_select, line_set)
    def course_names(self):
        try:
            return sorted(p.stem for p in self.courses.glob('*.json') if NAME_RE.match(p.stem))
        except OSError:
            return []

    def course_titles(self):
        """{name: the course's name for people} for the course files that have one."""
        titles = {}
        for name in self.course_names():
            try:
                title = json.loads((self.courses / f'{name}.json').read_text(encoding='utf-8')).get('name')
            except (OSError, ValueError, AttributeError):
                continue
            if isinstance(title, str) and title:
                titles[name] = title[:40]
        return titles

    @staticmethod
    def valid_line(data):
        """LapLine checks the values (lap.py), so the limits are the same as on the logger's own screens."""
        from lap import LapLine  # here, not at the top: the PC tools import this module only to sign
        from pydantic import ValidationError
        try:
            return LapLine.model_validate({**data, 'enabled': True})
        except ValidationError as exc:
            raise Refused('bad line: ' + '; '.join(
                f"{'.'.join(map(str, e['loc'])) or 'line'}: {e['msg']}" for e in exc.errors()[:3])) from None

    def course_line(self, name):
        if not isinstance(name, str) or not NAME_RE.match(name):
            raise Refused('bad course name')
        try:
            data = json.loads((self.courses / f'{name}.json').read_text(encoding='utf-8'))
        except FileNotFoundError:
            raise Refused(f'no course {name}', courses=self.course_names()) from None
        except (OSError, ValueError):
            raise Refused(f'course {name} cannot be read') from None
        if not isinstance(data, dict) or data.get('id') != name or not isinstance(data.get('line'), dict):
            raise Refused(f'course {name} is not a course file')
        return self.valid_line({k: v for k, v in data['line'].items() if k != 'set_at'})

    def typed_line(self, arg):
        """The lines as sent: the control line (lat, lon; bearing and width_m optional) with start, goal
        and sectors, which are none when left out. The race options (shortest lap, laps to run, pit
        lane, ...) stay as they are unless sent too."""
        if not isinstance(arg, dict) or 'set_at' in arg or arg.get('enabled', True) is not True:
            raise Refused('bad line')
        if arg.get('lat') is None or arg.get('lon') is None:
            raise Refused('bad line: lat and lon required')
        from lap import LapLine
        width = LapLine.model_fields['width_m'].default
        return self.valid_line({**self.runtime.laps.line.model_dump(), 'bearing': None, 'width_m': width,
                                'start': None, 'goal': None, 'sectors': [], **arg})

    def change_line(self, line):
        laps = self.runtime.laps
        self.changed = line.model_dump(exclude={'set_at'}) != laps.line.model_dump(exclude={'set_at'})
        if not self.changed:
            return  # sent twice: the copy of the line before the first one stays
        try:
            if laps.path.exists():
                temp = laps.path.with_name(PREVIOUS_LAP + '.tmp')
                temp.write_bytes(laps.path.read_bytes())
                temp.replace(laps.path.with_name(PREVIOUS_LAP))
        except OSError:
            raise Refused('the line before the change could not be kept; nothing changed') from None
        laps.configure(line)  # drops the running lap when a line moved (SPEC.md 7-5)

    def line_summary(self):
        """What lap.json holds now, short enough for the LTE link: each line as [lat, lon, bearing,
        width_m], how many sector lines, the id shown with the QR code (lap.line_code) and the name of
        the course file on the logger that it equals, if any."""
        from lap import LapLine, line_code
        line = LapLine.model_validate(json.loads(self.runtime.laps.path.read_text(encoding='utf-8'))['line'])
        short = lambda g: None if g is None else [round(g.lat, 7), round(g.lon, 7), g.bearing, g.width_m]
        now = line.model_dump(exclude={'set_at'})
        name = None
        for candidate in self.course_names():
            try:
                if self.course_line(candidate).model_dump(exclude={'set_at'}) == now:
                    name = candidate
                    break
            except ValueError:
                pass
        return {'name': name, 'control': short(line.gate('control')), 'start': short(line.start), 'goal': short(line.goal),
                'sectors': len(line.sectors), 'id': line_code(line)[1], 'at': line.set_at, 'changed': self.changed}
