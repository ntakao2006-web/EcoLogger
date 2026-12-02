"""Print RPM, speed, CAN1 counts, LTE state and send timings every 2 s (runs ON the UNO Q).
  scp tools/dev/lte_reconnect/lte_watch.py unoq:/tmp/ && ssh unoq python3 /tmp/lte_watch.py 90
Columns: time rpm speed can1 can1_overflow dropped state frames last_sent_age_ms reconnects write_ms write_max_ms bytes_per_send receive_hz"""
import json,time,urllib.request,sys
def get(p): return json.load(urllib.request.urlopen('http://localhost:8080'+p,timeout=3))
n=int(sys.argv[1]) if len(sys.argv)>1 else 90
prev=None
for i in range(n):
    try:
        s=get('/api/status');t=get('/api/telemetry')['sample']
        h=s['hardware'];p=s['podium'];l=p.get('lte_send') or {}
        v=t['values'];c=t['can_signals']
        row=(time.strftime('%H:%M:%S'),v.get('RPM') or c.get('RPM'),v.get('Speed') or c.get('Speed'),h['can_counts'][0],h['can_overflow'][0],h['dropped'],p['state'],p['frames'],p['last_sent_age_ms'],p['reconnects'],l.get('write_ms'),l.get('write_max_ms'),l.get('bytes_per_send'),s['receive_hz'])
        print(*row,flush=True)
    except Exception as e: print('ERR',e,flush=True)
    time.sleep(2)
