"""Whether the USB-C dock is there (SP-7-4, SPEC.md M-3, 2026-12-14).

The dock brings the monitor (DASH), the camera and the USB microphone, and in the car also the power. Its USB hub
is the UNO Q's root port 1-1. When Linux boots without finding the dock (10/23: twice in three boots), the USB-C
port stays the PC's side and nothing of the dock comes back until a reboot with the dock connected; the recording,
the SD and the LTE carry on. A dock that only resets (its cable or its power out for a second or two, 12/12 and
12/14) is back by itself within about 6 s, so only a hub missing for MISSING_S in a row counts as "no dock".

state(): 'ok' (the hub is there), 'checking' (missing for less than MISSING_S) or 'missing'.
The DASH is on the dock, so 'missing' is shown where the dock is not needed: the phone's "EcoLogger 操作" (LTE)
and the PC's EcoLogger. The fix is a reboot with the dock connected (remote_command.py `reboot`).
"""
import time
from pathlib import Path

HUB = Path('/sys/bus/usb/devices/1-1')
MISSING_S = 30


class DockWatch:
    def __init__(self, hub=HUB, missing_s=MISSING_S, clock=time.monotonic):
        self.hub, self.missing_s, self.clock = Path(hub), missing_s, clock
        self.since = clock()  # missing since: EcoCapture starting counts, so a boot without the dock is caught

    def state(self):
        now = self.clock()
        try:
            present = self.hub.exists()
        except OSError:
            present = False
        if present:
            self.since = None
            return 'ok'
        if self.since is None:
            self.since = now
        return 'missing' if now - self.since >= self.missing_s else 'checking'
