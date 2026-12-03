"""Measure how long the LTE stream pauses when the link drops (runs ON the UNO Q, 2026-12-03).

Asks EcoCapture to end the running relay session once (POST /api/podium/drop, as a dead link
would), then reads /api/podium/events until the next frame went out and prints the pause and how
the connection was made (socket reopened on the warm modem, or the full modem start).

  scp tools/dev/lte_reconnect/drop_test.py unoq:/tmp/ && ssh unoq 'python3 /tmp/drop_test.py 3'

Needs the stream running (state "streaming") with the build that has /api/podium/drop.
Nothing is stored; the events stay in EcoCapture's own podium-events.jsonl.
"""
import json
import sys
import time
import urllib.error
import urllib.request

BASE = 'http://localhost:8080'


def get(path):
    return json.load(urllib.request.urlopen(BASE + path, timeout=5))


def post(path):
    # EcoCapture takes operations only with this header (server.py, against other sites' pages).
    req = urllib.request.Request(BASE + path, data=b'', method='POST', headers={'X-EcoCapture': '1'})
    return json.load(urllib.request.urlopen(req, timeout=5))


def wait_streaming(limit):
    until = time.time() + limit
    while time.time() < until:
        if get('/api/status')['podium']['state'] == 'streaming':
            return True
        time.sleep(1)
    return False


def one(n):
    if not wait_streaming(120):
        print(f'#{n}: not streaming after 120 s, stop');return False
    time.sleep(20)  # let it settle so the next pause is not mixed with the last one
    asked = time.time()
    try:
        post('/api/podium/drop')
    except urllib.error.HTTPError as exc:
        print(f'#{n}: drop refused ({exc.code})');return False
    end = first = None
    until = time.time() + 240
    while time.time() < until and not first:
        time.sleep(1)
        for e in get('/api/podium/events'):
            if e['t'] < asked - 1:
                continue
            if e['event'] == 'session_end' and not end:
                end = e
            elif e['event'] == 'first_frame' and end and e['t'] > end['t']:
                first = e
    if not end:
        print(f'#{n}: no session_end within 240 s');return False
    if not first:
        print(f'#{n}: ended ({end.get("reason")}), no frame within 240 s');return False
    phases = {k: v for k, v in (first.get('phases') or {}).items() if v}
    print(f'#{n}: pause {first["t"] - end["t"]:.1f} s  keep_modem={end.get("keep_modem")}  '
          f'reopen={first.get("reopen")}  phases={phases}')
    send = first.get('lte_send') or {}
    print(f'     first sends: write_ms={send.get("write_ms")} prompt_ms={send.get("prompt_ms")} '
          f'ring_waits={send.get("ring_waits")} ring_wait_ms={send.get("ring_wait_ms")}')
    return True


if __name__ == '__main__':
    for i in range(1, int(sys.argv[1]) + 1 if len(sys.argv) > 1 else 2):
        if not one(i):
            break
