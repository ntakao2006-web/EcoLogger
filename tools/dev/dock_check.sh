#!/bin/sh
# SP-7-4（2026-12-11）：ドックを後からつないだときに本体のUSB-Cの口が直せるかを、本体の上で調べる道具。
# 本体（UNO Q、arduino）で動かす。rootの作業は flash-mcu.sh と同じく EcoCapture の像から nsenter で行う。
#   sh dock_check.sh snapshot        読むだけ：USBの木・Type-Cの口・USBの役割・HDMI・録画とDASHのサービス・カーネルの記録の最後
#   sh dock_check.sh host            USBの役割を host に強制する（/sys/kernel/debug/usb/4e00000.usb/mode へ host）。前後の状態も出す
#   sh dock_check.sh restart-users   ドックの先を使うサービス（録画・DASH）を起こし直す（host にしたあと、カメラ・画面が戻るかを見る）
# 書き換えるのは host と restart-users だけ。どちらも起動し直せば元に戻る（役割は起動時に決まり直す）。
set -u
host_sh() {
    docker run --rm --privileged --pid=host --user 0 \
        --entrypoint /usr/bin/nsenter ecocapture-web:0.2.0 \
        -t 1 -m -p -- /bin/sh "$@"
}
snapshot() {
    echo "== $(date -u +%FT%TZ) 起動から $(cut -d' ' -f1 /proc/uptime) 秒"
    echo "== lsusb"; lsusb 2>&1
    echo "== /sys/bus/usb/devices"; ls /sys/bus/usb/devices 2>&1 | tr '\n' ' '; echo
    echo "== typec"; ls /sys/class/typec 2>&1 | tr '\n' ' '; echo
    for f in data_role power_role port_type; do printf '%s: ' "$f"; cat /sys/class/typec/port0/$f 2>&1; done
    echo "== usb_role"; for r in /sys/class/usb_role/*; do printf '%s: ' "$r"; cat "$r/role" 2>&1; done
    echo "== UDC"; for u in /sys/class/udc/*; do printf '%s: ' "$u"; cat "$u/state" 2>&1; done
    echo "== HDMI"; for c in /sys/class/drm/card*-*; do printf '%s: ' "$c"; cat "$c/status" 2>&1; done
    echo "== video4linux・音"; ls /dev/video* 2>&1 | tr '\n' ' '; echo; cat /proc/asound/cards 2>&1
    echo "== サービス"; for s in ecologger-video ecocapture-dash ecologger-display ecologger-display-watch; do printf '%s: ' "$s"; systemctl is-active "$s" 2>&1; done
    echo "== root：USBの役割（debugfs）とカーネルの記録の最後"
    host_sh -c 'cat /sys/kernel/debug/usb/4e00000.usb/mode 2>&1; dmesg | tail -n 25'
}
case "${1:-snapshot}" in
    snapshot) snapshot ;;
    host)
        snapshot
        echo "== host へ"
        host_sh -c 'echo host > /sys/kernel/debug/usb/4e00000.usb/mode; echo "書いた: $?"; sleep 5; cat /sys/kernel/debug/usb/4e00000.usb/mode'
        sleep 5; snapshot ;;
    restart-users)
        for s in ecologger-video ecocapture-dash; do host_sh -c "systemctl restart $s; echo '$s:' \$?"; done
        sleep 10; snapshot ;;
    *) echo "使い方: sh dock_check.sh [snapshot|host|restart-users]" >&2; exit 2 ;;
esac
