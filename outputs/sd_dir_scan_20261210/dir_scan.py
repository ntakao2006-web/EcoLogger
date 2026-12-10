"""SP-31 check on the board: stop SD logging (LOG0) and read the whole root directory of the SD card.
Counts EL entries, deleted and free slots, directory clusters, card size. Reads only (no writes).
Run only while ecocapture-web is stopped (one Router client at a time)."""
import asyncio, json, struct, sys, time
sys.path.insert(0, '/app')
from telemetry_bridge import TelemetryBridge


async def main():
    b = TelemetryBridge()
    print('LOG0:', await b.command('LOG0'))
    state = json.loads(await b.call('logger.status'))
    print('sd_logging', state['sd_logging'], 'sd_file', state['sd_file'], 'sd_alloc_ms', state.get('sd_alloc_ms'))
    reads = [0, 0.0]

    async def read(lba):
        t = time.monotonic()
        data = bytes.fromhex((await b.sector(lba))[5:])
        reads[0] += 1; reads[1] += time.monotonic() - t
        return data
    mbr = await read(0)
    start, size = struct.unpack_from('<II', mbr, 454)
    bpb = await read(start)
    spc, reserved, fats = bpb[13], struct.unpack_from('<H', bpb, 14)[0], bpb[16]
    fsz, cluster = struct.unpack_from('<I', bpb, 36)[0], struct.unpack_from('<I', bpb, 44)[0]
    base = start + reserved + fats * fsz
    clusters = (start + size - base) // spc
    print(f'partition {size * 512 / 1e9:.2f} GB, cluster {spc * 512 // 1024} KiB, data clusters {clusters}, '
          f'1 MiB files that fit {clusters * spc * 512 // (1 << 20)}')
    live, deleted, free, other, dir_clusters = [], 0, 0, 0, 0
    t0 = time.monotonic()
    for _ in range(128):
        dir_clusters += 1
        for s in range(spc):
            sector = await read(base + (cluster - 2) * spc + s)
            for off in range(0, 512, 32):
                e = sector[off:off + 32]
                if e[0] == 0:
                    free += 1
                elif e[0] == 0xe5:
                    deleted += 1
                elif e[:2] == b'EL' and e[8:11] == b'BIN' and e[11] == 0x20:
                    live.append((int(e[2:8]), struct.unpack_from('<I', e, 28)[0]))
                else:
                    other += 1
        fat = await read(start + reserved + cluster * 4 // 512)
        cluster = struct.unpack_from('<I', fat, cluster * 4 % 512)[0] & 0x0fffffff
        if cluster >= 0x0ffffff8:
            break
    live.sort()
    print(f'directory clusters {dir_clusters} ({dir_clusters * spc} sectors), read in {time.monotonic() - t0:.1f} s '
          f'over the bridge ({reads[1] / reads[0] * 1000:.1f} ms per sector incl. RPC)')
    print(f'EL entries {len(live)}  deleted {deleted}  free {free}  other {other}')
    if live:
        print(f'oldest EL{live[0][0]:06d}  newest EL{live[-1][0]:06d}  index span {live[-1][0] - live[0][0] + 1}')
        print(f'live data {sum(s for _, s in live) / 1e9:.2f} GB')
    await b.close()

asyncio.run(main())
