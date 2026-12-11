#!/usr/bin/env python3
"""Make sure the monitor's sound (the board's own card ArduinoImolaHPH, out through the video bridge to HDMI) is
there after every start, and bring it up when it is not (SP-12-3, 2026-12-11).

On 2026-12-10 the UNO Q started twice without it: the audio DSP (remoteproc "adsp") was up, but the audio
services on it (APR) never appeared, the LPASS pin controller waited for its 'audio' clock for good and no card
was made, so the dash's warnings (oil pressure, oil and water temperature) could not sound. Stopping and starting
the DSP once brought the services and the card up in about 10 s (tried on the road, nothing else stopped: the
logging, LTE, video and its USB microphone do not use the DSP).

What this does, once after start (systemd, root):
  1. waits for the card while the system is still starting (until uptime --settle-s, 90 s: the kernel gives up
     the deferred probes at about 40 s);
  2. if there is still none, restarts the "adsp" remoteproc and waits up to --wait-s for the card, at most
     --tries times;
  3. turns on the route the dash plays through (amixer, as ecocapture_dash.py does when it starts);
  4. writes what it found to --state (JSON) and one line to the journal.
--check only reads (card present?, which remoteproc is the DSP and its state) and changes nothing.
"""
import argparse
import json
import os
import subprocess
import sys
import time

CARD = 'ArduinoImolaHPH'
ROUTE = 'SEC_MI2S_RX Audio Mixer MultiMedia4'


def has_card(asound='/proc/asound'):
    """Whether a sound card with the id CARD is registered (/proc/asound/cardN/id)."""
    try:
        names = os.listdir(asound)
    except OSError:
        return False
    for name in names:
        if name.startswith('card') and name[4:].isdigit():
            try:
                with open(os.path.join(asound, name, 'id'), encoding='utf-8') as f:
                    if f.read().strip() == CARD:
                        return True
            except OSError:
                pass
    return False


def find_dsp(root='/sys/class/remoteproc', name='adsp'):
    """The remoteproc directory whose name is the audio DSP, or None."""
    try:
        entries = sorted(os.listdir(root))
    except OSError:
        return None
    for entry in entries:
        path = os.path.join(root, entry)
        try:
            with open(os.path.join(path, 'name'), encoding='utf-8') as f:
                if f.read().strip() == name:
                    return path
        except OSError:
            pass
    return None


def read(path, default=''):
    try:
        with open(path, encoding='utf-8') as f:
            return f.read().strip()
    except OSError:
        return default


def uptime(path='/proc/uptime'):
    return float(read(path, '0').split()[0] or 0)


def wait_for(cond, seconds, clock=time.monotonic, sleep=time.sleep, step=1.0):
    """Polls cond() until it is true or seconds have gone; returns its last value."""
    end = clock() + seconds
    while True:
        if cond():
            return True
        if clock() >= end:
            return False
        sleep(step)


def restart_dsp(dsp, sleep=time.sleep):
    """Stop (when it runs) and start the remoteproc. Raises OSError when the state file refuses."""
    state = os.path.join(dsp, 'state')
    if read(state) == 'running':
        with open(state, 'w', encoding='utf-8') as f:
            f.write('stop')
        sleep(2)
    with open(state, 'w', encoding='utf-8') as f:
        f.write('start')


def route_on(run=subprocess.run):
    """The dash's route on (on from the start in the card's own settings, so this is only in case)."""
    try:
        return run(['amixer', '-q', '-c', CARD, 'cset', f'name={ROUTE}', 'on'],
                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False


def ensure(settle_s=90.0, wait_s=30.0, tries=2, asound='/proc/asound', rproc='/sys/class/remoteproc',
           up=uptime, clock=time.monotonic, sleep=time.sleep, run=subprocess.run):
    """Does steps 1 to 3 and returns what happened (a dict for the state file)."""
    result = {'card': False, 'restarts': 0, 'dsp': None, 'error': None, 'route': None}
    present = lambda: has_card(asound)
    wait_for(present, max(0.0, settle_s - up()), clock, sleep)
    dsp = find_dsp(rproc)
    result['dsp'] = os.path.basename(dsp) if dsp else None
    while not present() and result['restarts'] < tries:
        if not dsp:
            result['error'] = 'no adsp remoteproc'
            break
        try:
            restart_dsp(dsp, sleep)
        except OSError as e:
            result['error'] = f'restart: {e}'
            break
        result['restarts'] += 1
        wait_for(present, wait_s, clock, sleep)
    result['card'] = present()
    if result['card']:
        result['route'] = route_on(run)
    return result


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    p.add_argument('--check', action='store_true', help='only read and print; change nothing')
    p.add_argument('--settle-s', type=float, default=90.0)
    p.add_argument('--wait-s', type=float, default=30.0)
    p.add_argument('--tries', type=int, default=2)
    p.add_argument('--state', default='/run/ecocapture-audio.json')
    a = p.parse_args(argv)
    if a.check:
        dsp = find_dsp()
        print(json.dumps({'card': has_card(), 'dsp': os.path.basename(dsp) if dsp else None,
                          'dsp_state': read(os.path.join(dsp, 'state')) if dsp else None,
                          'uptime_s': round(uptime())}))
        return 0
    result = ensure(a.settle_s, a.wait_s, a.tries)
    result['at'] = time.strftime('%Y-%m-%dT%H:%M:%S%z')
    try:
        with open(a.state, 'w', encoding='utf-8') as f:
            json.dump(result, f)
    except OSError:
        pass
    if result['card']:
        print(f"audio: {CARD} present" + (f" after {result['restarts']} DSP restart(s)" if result['restarts'] else '')
              + ('' if result['route'] else ' (route not set)'))
        return 0
    print(f"audio: {CARD} missing after {result['restarts']} DSP restart(s): {result['error'] or 'no card'}"
          ' - the dash warnings will not sound', file=sys.stderr)
    return 1


if __name__ == '__main__':
    sys.exit(main())
