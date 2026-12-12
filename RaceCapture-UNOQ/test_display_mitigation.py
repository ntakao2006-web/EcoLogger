import os
import shutil
import signal
import subprocess
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch

import display_load_control as load
import hdmi_display


XRANDR = """Screen 0: minimum 320 x 200, current 1920 x 1080
DP-1 connected primary 1920x1080+0+0
   1920x1080     60.00*+
   1280x800      59.91
   1280x720      60.00
HDMI-1 disconnected
"""


class DisplayMitigationTests(unittest.TestCase):
    def test_prefers_1080p_the_usb_c_video_can_show(self):
        modes = hdmi_display.parse_modes(XRANDR)
        self.assertEqual(modes, ["1920x1080", "1280x800", "1280x720"])
        self.assertEqual(hdmi_display.choose_mode(modes), "1920x1080")
        self.assertEqual(hdmi_display.choose_mode(["3840x2160", "1920x1080", "1280x720"]), "1920x1080")

    def test_falls_back_to_largest_bounded_mode(self):
        self.assertEqual(hdmi_display.choose_mode(["2560x1440", "1024x600", "800x480"]), "1024x600")

    def test_configure_cycles_output_before_setting_mode(self):
        calls = []

        def run(command, **_):
            calls.append(command)
            return type("Done", (), {"returncode": 0, "stdout": XRANDR if "--query" in command else "", "stderr": ""})()

        with tempfile.TemporaryDirectory() as temporary:
            status = Path(temporary) / "status"
            status.write_text("connected\n")
            with patch.object(hdmi_display, "STATUS_PATH", status), \
                 patch.object(hdmi_display.subprocess, "run", run), \
                 patch.object(hdmi_display.time, "sleep"):
                result = hdmi_display.configure()
        self.assertEqual(result["selected_mode"], "1920x1080")
        self.assertEqual(calls[1], ["/usr/bin/xrandr", "--output", "DP-1", "--off"])
        self.assertEqual(calls[2][:5], ["/usr/bin/xrandr", "--output", "DP-1", "--mode", "1920x1080"])

    def test_signals_only_display_service_cgroup(self):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary)
            group = root / "ecocapture-native.service"
            group.mkdir()
            (group / "cgroup.procs").write_text("123\n456\n")
            with patch.object(load, "CGROUP_ROOT", root), patch.object(load.os, "kill") as kill:
                self.assertEqual(load.set_paused("ecocapture-native", True), 2)
            kill.assert_any_call(123, signal.SIGSTOP)
            kill.assert_any_call(456, signal.SIGSTOP)
            with self.assertRaises(ValueError):
                load.set_paused("ecocapture-web-start", True)


TRANSPORT = Path(__file__).with_name("display_transport.sh")
TICK = 0.05  # the script's 1 s, sped up


@unittest.skipUnless(shutil.which("sh") and os.name == "posix", "display_transport.sh needs a POSIX sh")
class DisplayTransportTests(unittest.TestCase):
    """display_transport.sh vnc against a made-up connector status and dock USB hub (SP-7-4, 2026-12-12): on the
    UNO Q a dock whose cable was out for a second or two came back by itself, but the monitor stayed dark until
    hdmi_display.py cycled the output, because the 3 s loop never saw the 2 s without HDMI."""

    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.dir, True)
        self.status = self.dir / "status"
        self.dock = self.dir / "1-1"
        self.calls = self.dir / "calls"
        setter = self.dir / "hdmi_set"
        setter.write_text(f"#!/bin/sh\necho set >> '{self.calls}'\n")
        setter.chmod(0o755)
        self.setter = setter
        self.proc = None

    def tearDown(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()
            self.proc.wait(5)

    def start(self, connected=True, dock=True):
        self.set_hdmi(connected)
        if dock:
            self.dock.mkdir()
        env = {**os.environ, "LOGGER_V2_DP_STATUS": str(self.status), "LOGGER_V2_DOCK_USB": str(self.dock),
               "LOGGER_V2_HDMI_SET": str(self.setter), "LOGGER_V2_DISPLAY_TICK": str(TICK)}
        self.proc = subprocess.Popen(["sh", str(TRANSPORT), "vnc"], env=env,
                                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        self.wait(12)

    def set_hdmi(self, connected):
        self.status.write_text("connected\n" if connected else "disconnected\n")

    def wait(self, ticks):
        time.sleep(ticks * TICK)

    def count(self):
        return len(self.calls.read_text().splitlines()) if self.calls.exists() else 0

    def dock_reset(self, hdmi_off=(2, 4), usb_off=(0, 5)):
        """The 12/12 reset on the script's clock, in ticks: the USB hub gone from 0 to 5, the HDMI from 2 to 4."""
        for t in range(7):
            if t == usb_off[0]:
                self.dock.rmdir()
            if t == hdmi_off[0]:
                self.set_hdmi(False)
            if t == hdmi_off[1]:
                self.set_hdmi(True)
            if t == usb_off[1]:
                self.dock.mkdir()
            self.wait(1)

    def test_sets_the_mode_once_at_start(self):
        self.start()
        self.assertEqual(self.count(), 1)
        self.wait(20)
        self.assertEqual(self.count(), 1, "nothing happened: no more mode sets")

    def test_a_short_dock_reset_cycles_the_output_once(self):
        self.start()
        self.dock_reset()
        self.wait(14)
        self.assertEqual(self.count(), 2, "the 2 s without HDMI was missed: the monitor stays dark")
        self.wait(20)
        self.assertEqual(self.count(), 2)

    def test_waits_for_the_dock_to_be_all_back(self):
        self.start()
        self.dock.rmdir()
        self.set_hdmi(False)
        self.wait(2)
        self.set_hdmi(True)
        self.wait(14)
        self.assertEqual(self.count(), 1, "the HDMI is back but the dock's USB is not: wait")
        self.dock.mkdir()
        self.wait(14)
        self.assertEqual(self.count(), 2)

    def test_nothing_on_the_root_port_is_not_a_reset(self):
        self.start(dock=False)  # booted on a PC: the USB-C is in device mode
        self.wait(20)
        self.assertEqual(self.count(), 1)

    def test_the_usb_alone_going_away_still_counts(self):
        self.start()
        self.dock_reset(hdmi_off=(9, 9))  # the HDMI never seen gone, the dock's hub gone and back
        self.wait(14)
        self.assertEqual(self.count(), 2)


if __name__ == "__main__":
    unittest.main()
