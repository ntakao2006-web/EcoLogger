# FW-1〜FW-3を本体へ書いた記録（2026-12-13）

| ファイル | 中身 |
|---|---|
| `image-audit_device.json` | 本体で組んだ像の大きさ（静的集計43,788 B・像58,388 B・`d566b2d7…`） |
| `image-audit_pc.json` | 同じソースをPCで組んだ大きさ（区画ごとの大きさは本体と同じ。像のSHA-256は記号の名前の分だけ違う） |
| `watch_10min.txt` | 書いたあと1分ごとに10分、本体の状態のJSONから抜いた値 |

- 書く前：12/12のSP-7-8の像（静的集計130,340 B・`52d0c8ff…`）。控えはPC `Documents\UNOQ_fw_backup\2026-12-13-refactor\`と本体`~/fw_refactor_20261213/`
- 組む前の比べで、本体の`.text`が4 B多かった。理由はPCの写しの`bridge.h`に、本体の`build.sh`が組むたびにかける手直し（更新の待ちを`k_msleep(1)`にする）が無かったこと。PCの写しを本体のものにそろえると、区画ごとに一致した
- 書いたあと10分：受信95〜101 Hz。IMUの取りこぼし`dropped`は起動直後の352のまま。`sd_queue_dropped`・`sd_errors`・`imu_resets`・`gnss_errors`・`lte_overflows`・`bridge_errors`・`mcu_resets`は0。`sd_queue_max`は最大1,906（書く前2,021）。`can_overflow`は書く前と同じ`[0, 1]`
- まだ見ていないこと：走行中（CAN1・OBDの読み出しを含む）と、長い時間の通電
