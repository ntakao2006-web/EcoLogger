import asyncio
import json
import tempfile
import time
import unittest
from pathlib import Path

from lap import LapLine, LapTimer
from remote_command import COMMAND_WINDOW_MS, RemoteCommands, sign, write_private

SECRET = '00112233445566778899aabbccddeeff' * 2
NOW_MS = 1_794_000_000_000


class FakeRuntime:
    def __init__(self, root):
        self.laps = LapTimer(root)
        self.laps.configure(LapLine(enabled=True, lat=38.14, lon=140.77, bearing=97.5, width_m=50))
        self.logging = False
        self.log_error = None
        self.video = {'recording': True}

    def status(self):
        return {'logging': {'active': self.logging, 'elapsed_s': 12.4 if self.logging else 0, 'error': self.log_error}, 'receive_hz': 99.5,
                'hardware': {'sd_logging': self.logging}, 'video': self.video}


def command(op, arg=None, command_id='0123456789abcdef', t=NOW_MS, secret=SECRET):
    return {'id': command_id, 't': t, 'op': op, 'arg': arg, 'sig': sign(secret, command_id, t, op, arg)}


class RemoteCommandTests(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        write_private(self.root / 'private' / 'remote_command.json', {'secret': SECRET})
        self.runtime = FakeRuntime(self.root)
        self.gnss = NOW_MS
        self.remote = RemoteCommands(self.root, self.runtime, lambda: self.gnss)

        async def start():
            self.runtime.logging = True
        self.remote.actions['log_start'] = start

    def tearDown(self):
        self.dir.cleanup()

    def run_command(self, cmd, remote=None):
        return asyncio.run((remote or self.remote).run(cmd))

    def test_status_answers_with_the_lap_and_logging(self):
        result = self.run_command(command('status'))
        self.assertTrue(result['ok'])
        self.assertEqual(result['status']['lap']['count'], 0)
        self.assertFalse(result['status']['logging'])
        self.assertLess(len(json.dumps(result)), 400)  # small: it goes back up the LTE link
        self.assertIsNone(result['status']['log_error'])
        self.assertIsNone(result['status']['rec_min'])  # a video status without it

    def test_status_says_how_long_it_can_still_record(self):
        self.runtime.video = {'recording': True, 'record_min': 37, 'evict': {'count': 4, 'bytes': 3 << 30, 'safe_minutes': 37}}
        result = self.run_command(command('status'))
        self.assertEqual(result['status']['rec_min'], 37)
        self.assertIsNone(result['status']['held_min'])  # a logger before SP-34
        self.assertLess(len(json.dumps(result)), 400)

    def test_status_says_why_it_is_not_recording(self):
        self.runtime.logging = False
        self.runtime.log_error = '内蔵ストレージの空き容量が不足しています'
        result = self.run_command(command('status'))
        self.assertEqual(result['status']['log_error'], 'storage')
        self.assertLess(len(json.dumps(result)), 400)

    def test_lap_count_is_corrected_and_kept(self):
        result = self.run_command(command('lap_count', 7))
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['status']['lap']['count'], 7)
        self.assertEqual(LapTimer(self.root).state['count'], 7)  # saved

    def test_lap_count_out_of_range_is_refused(self):
        self.assertFalse(self.run_command(command('lap_count', -1))['ok'])
        self.assertFalse(self.run_command(command('lap_count', '3', command_id='1123456789abcdef'))['ok'])

    def test_lap_reset(self):
        self.runtime.laps.set_count(5)
        self.assertEqual(self.run_command(command('lap_reset'))['status']['lap']['count'], 0)

    def test_lap_start_needs_gnss_time_and_does_not_restart_a_running_lap(self):
        self.assertFalse(self.run_command(command('lap_start'))['ok'])  # no fix seen by the lap timer yet
        self.runtime.laps.latest_utc = (NOW_MS, time.monotonic())
        result = self.run_command(command('lap_start', command_id='2123456789abcdef'))
        self.assertTrue(result['ok'], result)
        self.assertTrue(result['status']['lap']['running'])
        self.assertEqual(result['status']['lap']['current'], 1)
        self.assertEqual(self.runtime.laps.state['race_start_ms'], self.runtime.laps.state['lap_start_ms'])
        again = self.run_command(command('lap_start', command_id='3123456789abcdef'))
        self.assertFalse(again['ok'])
        self.assertIn('already running', again['message'])

    def test_log_start(self):
        result = self.run_command(command('log_start'))
        self.assertTrue(result['ok'])
        self.assertTrue(result['status']['logging'])
        self.assertEqual(self.run_command(command('log_start', command_id='4123456789abcdef'))['message'], 'already logging')

    def test_wrong_secret_or_changed_argument_is_refused(self):
        self.assertEqual(self.run_command(command('lap_reset', secret='ff' * 32))['message'], 'bad signature')
        cmd = command('lap_count', 3, command_id='5123456789abcdef')
        cmd['arg'] = 30
        self.assertEqual(self.run_command(cmd)['message'], 'bad signature')
        self.assertEqual(self.runtime.laps.state['count'], 0)

    def test_a_command_runs_once_even_after_a_restart(self):
        self.runtime.laps.set_count(4)
        cmd = command('lap_reset')
        self.assertTrue(self.run_command(cmd)['ok'])
        self.runtime.laps.set_count(4)
        again = RemoteCommands(self.root, self.runtime, lambda: self.gnss)
        self.assertEqual(self.run_command(cmd, again)['message'], 'already used')
        self.assertEqual(self.runtime.laps.state['count'], 4)

    def test_old_commands_are_refused_only_when_gnss_time_is_known(self):
        old = command('status', t=NOW_MS - COMMAND_WINDOW_MS - 1)
        self.assertEqual(self.run_command(old)['message'], 'too old or from the future')
        self.gnss = None  # no fix: the id and the signature still protect
        self.assertTrue(self.run_command(command('status', command_id='6123456789abcdef', t=NOW_MS - COMMAND_WINDOW_MS - 1))['ok'])

    def test_no_secret_on_the_logger(self):
        (self.root / 'private' / 'remote_command.json').unlink()
        self.assertEqual(self.run_command(command('status'))['message'], 'no secret on the logger')

    def test_unknown_or_malformed_commands(self):
        self.assertEqual(self.run_command(command('shell', 'rm -rf /'))['message'], 'unknown op shell')
        self.assertEqual(self.run_command({'id': 'x'})['message'], 'bad command')
        self.assertEqual(self.run_command('lap_reset')['message'], 'bad command')

    def test_finished_race_counts_again_after_a_correction(self):
        laps = self.runtime.laps
        laps.state.update(finished=True, count=7, race_end_ms=NOW_MS)
        self.assertTrue(self.run_command(command('lap_count', 6))['ok'])
        self.assertFalse(laps.state['finished'])


COURSE = Path(__file__).resolve().parents[1] / 'tools' / 'setups' / 'courses' / 'sugo.json'
# deploy.sh runs this test inside the image on the UNO Q, where the repository's tools/ is not there.
# Then use this copy of the SUGO course (tools/setups/courses/sugo.json as of 2026-11-15, without the notes).
COURSE_FALLBACK = {
    'format': 1, 'id': 'sugo', 'name': 'スポーツランドSUGO 国際レーシングコース',
    'line': {'enabled': True, 'lat': 38.1423416, 'lon': 140.777718, 'bearing': 97.5, 'width_m': 50.0,
             'min_lap_s': 60.0, 'max_lap_s': 3600.0, 'start': None, 'goal': None, 'total_laps': None,
             'time_limit_s': None, 'margin_s': None, 'pit_offset_m': 11.0, 'pit_max_kmh': 80.0,
             'sectors': [{'lat': 38.1392767, 'lon': 140.7787425, 'bearing': 71.0, 'width_m': 30.0},
                         {'lat': 38.13847, 'lon': 140.7774769, 'bearing': 253.5, 'width_m': 30.0},
                         {'lat': 38.1408947, 'lon': 140.7730358, 'bearing': 252.5, 'width_m': 30.0}]},
    'dash': {'pit_speed_limit_kmh': 60, 'pit_speed_warn_kmh': 56, 'pit_lane_max_kmh': 80},
    'confirm': {'racing_speed_kmh': 100},
}
COURSE_TEXT = (COURSE.read_text(encoding='utf-8') if COURSE.exists()
               else json.dumps(COURSE_FALLBACK, ensure_ascii=False, indent=1))
LINE ={'lat': 36.5331, 'lon': 140.2267, 'bearing': 180.0, 'width_m': 20,
        'sectors': [{'lat': 36.53, 'lon': 140.23, 'bearing': 90, 'width_m': 25}]}


class LineCommandTests(RemoteCommandTests):
    """course_select and line_set (2026-11-13). The tests above run again with a course file in place."""
    def setUp(self):
        super().setUp()
        folder = self.root / 'setups' / 'courses'
        folder.mkdir(parents=True)
        (folder / 'sugo.json').write_text(COURSE_TEXT, encoding='utf-8')
        self.course = json.loads(COURSE_TEXT)
        self.kept = self.root / 'lap.json.bak-remote'
        self.runtime.logging = True
        self.started = []

        async def start():
            self.started.append(1)
        self.remote.actions['log_start'] = start

    def saved_line(self):
        return json.loads((self.root / 'lap.json').read_text(encoding='utf-8'))['line']

    def test_log_start(self):  # the parent's version starts from a stopped recording
        self.assertEqual(self.run_command(command('log_start'))['message'], 'already logging')

    def test_status_answers_with_the_lap_and_logging(self):
        result = self.run_command(command('status'))
        self.assertTrue(result['status']['logging'])
        self.assertNotIn('line', result)  # only the line commands carry it
        self.assertLess(len(json.dumps(result)), 400)

    def test_course_list_changes_nothing_and_names_the_courses_and_the_line_now(self):
        before = (self.root / 'lap.json').read_bytes()
        listed = self.run_command(command('course_list'))
        self.assertEqual((listed['ok'], listed['courses']), (True, ['sugo']))
        self.assertEqual(listed['titles'], {'sugo': self.course['name']})
        self.assertEqual((listed['line']['name'], listed['line']['changed']), (None, False))  # a line no course file holds
        self.assertEqual((self.root / 'lap.json').read_bytes(), before)
        self.assertFalse(self.kept.exists())
        self.run_command(command('course_select', {'name': 'sugo'}, command_id='1' * 16))
        after = self.run_command(command('course_list', command_id='2' * 16))
        self.assertEqual((after['line']['name'], after['line']['changed']), ('sugo', False))
        self.assertLess(len(json.dumps(after)), 700)
        self.runtime.laps.configure(LapLine())  # no line at all
        self.assertIsNone(self.run_command(command('course_list', command_id='3' * 16))['line'])

    def test_course_select_sets_the_line_and_answers_with_what_was_read_back(self):
        before = self.saved_line()
        cmd = command('course_select', {'name': 'sugo'})
        result = self.run_command(cmd)
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['message'], 'course sugo set')
        want = self.course['line']
        self.assertEqual(result['line']['name'], 'sugo')
        self.assertEqual(result['line']['control'], [want['lat'], want['lon'], want['bearing'], want['width_m']])
        self.assertEqual((result['line']['sectors'], result['line']['start'], result['line']['goal']), (3, None, None))
        self.assertTrue(result['line']['changed'])
        saved = self.saved_line()
        self.assertEqual({k: saved[k] for k in want}, want)  # the whole line of the course file, as lap.json holds it
        self.assertEqual(LapTimer(self.root).line.sectors, self.runtime.laps.line.sectors)
        self.assertEqual(json.loads(self.kept.read_text(encoding='utf-8'))['line'], before)  # the line before is kept
        self.assertTrue(result['status']['logging'])  # the recording was not touched
        self.assertEqual(self.started, [])
        self.assertLess(len(json.dumps({'type': 'logger.config', 'data': {'command': cmd}}, separators=(',', ':'))), 300)
        self.assertLess(len(json.dumps({'type': 'logger.config', 'data': {'command_result': result}}, separators=(',', ':'))), 700)

    def test_course_select_takes_only_the_name_of_a_course_on_the_logger(self):
        before = self.saved_line()
        (self.root / 'outside.json').write_text(COURSE_TEXT, encoding='utf-8')
        bad = ['../outside', 'setups/courses/sugo', 'SUGO', 'sugo.json', '', 'a' * 33, 5, None]
        for i, name in enumerate(bad):
            with self.subTest(name=name):
                result = self.run_command(command('course_select', {'name': name}, command_id=f'{i:016x}'))
                self.assertEqual((result['ok'], result['message']), (False, 'bad course name'))
        for i, arg in enumerate(['sugo', None, {}, {'name': 'sugo', 'vehicle': 'ncec'}, ['sugo']]):
            with self.subTest(arg=arg):
                result = self.run_command(command('course_select', arg, command_id=f'{i:015x}f'))
                self.assertEqual((result['ok'], result['message']), (False, 'bad course name'))
        missing = self.run_command(command('course_select', {'name': 'motegi'}, command_id='a' * 16))
        self.assertEqual((missing['ok'], missing['message'], missing['courses']), (False, 'no course motegi', ['sugo']))
        self.assertNotIn('line', missing)
        self.assertEqual(self.saved_line(), before)
        self.assertFalse(self.kept.exists())

    def test_course_file_that_is_not_one_is_refused(self):
        folder = self.root / 'setups' / 'courses'
        (folder / 'other.json').write_text(COURSE_TEXT, encoding='utf-8')  # its id says sugo
        (folder / 'broken.json').write_text('{', encoding='utf-8')
        wide = {**self.course, 'id': 'wide', 'line': {**self.course['line'], 'width_m': 500}}
        (folder / 'wide.json').write_text(json.dumps(wide), encoding='utf-8')
        before = self.saved_line()
        self.assertEqual(self.run_command(command('course_select', {'name': 'other'}))['message'], 'course other is not a course file')
        self.assertEqual(self.run_command(command('course_select', {'name': 'broken'}, command_id='b' * 16))['message'], 'course broken cannot be read')
        self.assertIn('bad line: width_m', self.run_command(command('course_select', {'name': 'wide'}, command_id='c' * 16))['message'])
        self.assertEqual(self.saved_line(), before)

    def test_line_commands_are_signed_like_the_others(self):
        before = self.saved_line()
        self.assertEqual(self.run_command(command('course_select', {'name': 'sugo'}, secret='ff' * 32))['message'], 'bad signature')
        cmd = command('line_set', LINE, command_id='5123456789abcdef')
        cmd['arg'] = {**LINE, 'lat': 36.6}
        self.assertEqual(self.run_command(cmd)['message'], 'bad signature')
        self.assertTrue(self.run_command(command('line_set', LINE, command_id='6123456789abcdef'))['ok'])
        again = self.run_command(command('line_set', {**LINE, 'lat': 36.6}, command_id='6123456789abcdef'))
        self.assertEqual(again['message'], 'already used')
        old = command('course_select', {'name': 'sugo'}, command_id='7123456789abcdef', t=NOW_MS - COMMAND_WINDOW_MS - 1)
        self.assertEqual(self.run_command(old)['message'], 'too old or from the future')
        self.assertEqual(self.saved_line()['lat'], LINE['lat'])
        self.assertEqual(json.loads(self.kept.read_text(encoding='utf-8'))['line'], before)

    def test_line_set_puts_the_lines_in_and_keeps_the_race_options(self):
        laps = self.runtime.laps
        laps.configure(LapLine.model_validate({**laps.line.model_dump(), 'min_lap_s': 90, 'total_laps': 7,
                                               'goal': {'lat': 38.15, 'lon': 140.78, 'bearing': 10, 'width_m': 30}}))
        result = self.run_command(command('line_set', LINE))
        self.assertTrue(result['ok'], result)
        self.assertEqual(result['line']['control'], [36.5331, 140.2267, 180.0, 20.0])
        self.assertEqual((result['line']['sectors'], result['line']['goal'], result['line']['name']), (1, None, None))
        saved = self.saved_line()
        self.assertEqual((saved['min_lap_s'], saved['total_laps'], saved['goal'], saved['enabled']), (90, 7, None, True))
        self.assertEqual(saved['sectors'][0]['width_m'], 25)
        self.assertEqual(self.started, [])
        learned = self.run_command(command('line_set', {'lat': 36.5, 'lon': 140.2}, command_id='1' * 16))
        self.assertEqual(learned['line']['control'], [36.5, 140.2, None, 30.0])  # heading learned on the first pass
        self.assertEqual(learned['line']['sectors'], 0)

    def test_line_set_out_of_range_is_refused_and_nothing_changes(self):
        before = self.saved_line()
        bad = [{**LINE, 'lat': 99}, {**LINE, 'width_m': 1000}, {**LINE, 'bearing': 360}, {**LINE, 'shell': 'x'},
               {**LINE, 'sectors': [{'lat': 36.53, 'lon': 140.23}]}, {**LINE, 'sectors': [LINE['sectors'][0]] * 10},
               {**LINE, 'start': {'lat': 36.5, 'lon': 999}}, {**LINE, 'min_lap_s': 1}, {**LINE, 'lat': float('nan')},
               {**LINE, 'enabled': False}, {**LINE, 'set_at': 'x'}, {'bearing': 90}, 'sugo', None, [36.5, 140.2]]
        for i, arg in enumerate(bad):
            with self.subTest(arg=arg):
                result = self.run_command(command('line_set', arg, command_id=f'{i:016x}'))
                self.assertFalse(result['ok'], result)
                self.assertTrue(result['message'].startswith('bad line'), result)
                self.assertLess(len(result['message']), 300)
                self.assertNotIn('http', result['message'])
        self.assertEqual(self.saved_line(), before)
        self.assertFalse(self.kept.exists())

    def test_laps_count_from_the_next_pass_of_the_new_line(self):
        laps = self.runtime.laps
        laps.crossed(NOW_MS)
        laps.crossed(NOW_MS + 100_000)  # one lap in, the second running on the old line
        self.assertEqual((laps.state['count'], laps.state['lap_start_ms']), (1, NOW_MS + 100_000))
        result = self.run_command(command('course_select', {'name': 'sugo'}))
        self.assertEqual(result['status']['lap'], {**result['status']['lap'], 'count': 1, 'current': 0, 'running': False})
        self.assertEqual(len(laps.state['laps']), 1)  # what was recorded stays
        laps.crossed(NOW_MS + 150_000)  # first pass of the new line: starts a lap, ends none
        self.assertEqual((laps.state['count'], laps.state['lap_start_ms']), (1, NOW_MS + 150_000))
        laps.crossed(NOW_MS + 250_000)
        self.assertEqual((laps.state['count'], laps.state['last_s']), (2, 100.0))
        self.assertEqual(LapTimer(self.root).state['count'], 2)

    def test_the_same_line_again_changes_nothing_and_keeps_the_first_copy(self):
        before = self.saved_line()
        self.assertTrue(self.run_command(command('course_select', {'name': 'sugo'}))['ok'])
        self.runtime.laps.crossed(NOW_MS)
        again = self.run_command(command('course_select', {'name': 'sugo'}, command_id='1' * 16))
        self.assertEqual((again['ok'], again['message'], again['line']['changed']), (True, 'course sugo was already set', False))
        self.assertEqual(self.runtime.laps.state['lap_start_ms'], NOW_MS)  # the running lap goes on
        typed = self.run_command(command('line_set', {k: v for k, v in self.course['line'].items() if k != 'enabled'}, command_id='2' * 16))
        self.assertEqual((typed['message'], typed['line']['name']), ('line was already set', 'sugo'))
        self.assertEqual(json.loads(self.kept.read_text(encoding='utf-8'))['line'], before)

    def test_only_the_race_options_changed_keeps_the_running_lap(self):
        self.assertTrue(self.run_command(command('course_select', {'name': 'sugo'}))['ok'])
        self.runtime.laps.crossed(NOW_MS)
        line = {**self.course['line'], 'min_lap_s': 75}
        result = self.run_command(command('line_set', line, command_id='1' * 16))
        self.assertEqual((result['ok'], result['line']['changed'], result['line']['name']), (True, True, None))
        self.assertEqual(self.runtime.laps.state['lap_start_ms'], NOW_MS)
        self.assertEqual(self.saved_line()['min_lap_s'], 75)

    def test_the_whole_course_line_fits_one_message(self):
        cmd = command('line_set', self.course['line'])
        size = len(json.dumps({'type': 'logger.config', 'session_id': 3, 'data': {'command': cmd}}, separators=(',', ':')))
        self.assertLess(size, 1000)  # control line + pit lane + 3 sector lines; the relay socket takes frames up to 65536
        self.assertTrue(self.run_command(cmd)['ok'])


class DashDemoTests(unittest.TestCase):
    """The parked demo (2026-12-05): on only while the car stands, off by itself when it moves."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        write_private(self.root / 'private' / 'remote_command.json', {'secret': SECRET})
        self.speed = 0.3
        self.remote = RemoteCommands(self.root, FakeRuntime(self.root), lambda: NOW_MS, lambda: self.speed)
        self.n = 0

    def tearDown(self):
        self.dir.cleanup()

    def send(self, arg):
        self.n += 1
        return asyncio.run(self.remote.run(command('dash_demo', arg, command_id=f'{self.n:016x}')))

    def test_on_and_off_while_standing(self):
        result = self.send({'on': True})
        self.assertTrue(result['ok'], result)
        self.assertTrue(self.remote.dash_demo)
        self.assertTrue(result['status']['demo'])
        result = self.send({'on': False})
        self.assertTrue(result['ok'])
        self.assertFalse(self.remote.dash_demo)
        self.assertFalse(result['status']['demo'])

    def test_refused_while_moving_or_speed_unknown(self):
        self.speed = 42.0
        result = self.send({'on': True})
        self.assertFalse(result['ok'])
        self.assertIn('moving', result['message'])
        self.speed = None
        self.assertFalse(self.send({'on': True})['ok'])
        self.assertFalse(self.remote.dash_demo)
        self.assertTrue(self.send({'on': False})['ok'])  # switching off is never refused

    def test_bad_arg(self):
        for arg in (None, True, {'on': 1}, {'on': True, 'x': 1}):
            self.assertFalse(self.send(arg)['ok'], arg)
        self.assertFalse(self.remote.dash_demo)

    def test_moving_switches_it_off_for_good(self):
        self.send({'on': True})
        self.speed = 3.0
        self.remote.watch_speed()
        self.assertTrue(self.remote.dash_demo)  # GNSS jitter while parked
        self.speed = None
        self.remote.watch_speed()
        self.assertTrue(self.remote.dash_demo)  # a gap in the speed is not moving
        self.speed = 12.0
        self.remote.watch_speed()
        self.assertFalse(self.remote.dash_demo)
        self.speed = 0.0
        self.remote.watch_speed()
        self.assertFalse(self.remote.dash_demo)  # stopping again does not bring it back


class RebootTests(unittest.TestCase):
    """SP-7-4 (2026-12-14): restart Linux when it booted without the dock; only while the car stands."""

    def setUp(self):
        self.dir = tempfile.TemporaryDirectory()
        self.root = Path(self.dir.name)
        write_private(self.root / 'private' / 'remote_command.json', {'secret': SECRET})
        self.speed = 0.0
        self.runtime = FakeRuntime(self.root)
        self.remote = RemoteCommands(self.root, self.runtime, lambda: NOW_MS, lambda: self.speed)
        self.asked = 0

        async def reboot():
            self.asked += 1
        self.remote.actions['reboot'] = reboot
        self.n = 0

    def tearDown(self):
        self.dir.cleanup()

    def send(self, arg=None):
        self.n += 1
        return asyncio.run(self.remote.run(command('reboot', arg, command_id=f'{self.n:016x}')))

    def test_reboots_while_standing_and_answers_first(self):
        result = self.send()
        self.assertTrue(result['ok'], result)
        self.assertIn('rebooting', result['message'])
        self.assertEqual(self.asked, 1)
        self.assertIn('status', result)

    def test_refused_while_moving_or_speed_unknown(self):
        self.speed = 30.0
        result = self.send()
        self.assertFalse(result['ok'])
        self.assertIn('moving', result['message'])
        self.speed = None
        self.assertIn('not known', self.send()['message'])
        self.assertEqual(self.asked, 0)

    def test_signed_like_the_others(self):
        bad = command('reboot', command_id='00000000000000aa', secret='ff' * 32)
        self.assertEqual(asyncio.run(self.remote.run(bad))['message'], 'bad signature')
        self.assertEqual(self.asked, 0)

    def test_status_says_whether_the_dock_is_there(self):
        self.runtime.dock = 'missing'
        self.runtime.status = lambda: {'logging': {'active': True, 'elapsed_s': 5}, 'receive_hz': 99, 'hardware': {}, 'video': {}, 'dock': self.runtime.dock}
        self.assertEqual(self.remote.status()['dock'], 'missing')
        self.assertIsNone(RemoteCommands(self.root, FakeRuntime(self.root), lambda: NOW_MS).status()['dock'])


class PodiumRelayTests(unittest.TestCase):
    def test_command_goes_through_the_relay_and_the_answer_comes_back(self):
        from podium import PodiumSender

        class FakeWs:
            def __init__(self):
                self.sent = []

            async def send_json(self, data):
                self.sent.append(data)

        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            write_private(root / 'private' / 'remote_command.json', {'secret': SECRET})
            runtime = FakeRuntime(root)
            runtime.remote = RemoteCommands(root, runtime, lambda: NOW_MS)
            sender = PodiumSender(root, runtime)
            sender.relay_message(json.dumps({'type': 'logger.config', 'session_id': 3,
                                             'data': {'command': command('lap_count', 2)}}), None, False)
            ws = FakeWs()
            asyncio.run(sender.run_remote(ws))
            self.assertEqual(len(ws.sent), 1)
            answer = ws.sent[0]
            self.assertEqual(answer['type'], 'logger.config')
            self.assertTrue(answer['data']['command_result']['ok'])
            self.assertEqual(runtime.laps.state['count'], 2)
            self.assertEqual(sender.remote_pending, [])
            self.assertNotIn('sig', json.dumps(answer))


if __name__ == '__main__':
    unittest.main()
