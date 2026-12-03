#!/bin/sh
# Run as root on the UNO Q (after install-dash.sh): the boot splash (boot_splash.py) and a quiet boot, so that
# from power-on to the DASH the HDMI screen shows black and then the splash, not Linux's boot messages or the
# EcoCapture admin window (2026-12-03).
#   install-splash.sh          put it in place (takes effect at the next power-on)
#   install-splash.sh --undo   back to how it was: messages on screen, the login prompt on tty1, no splash
# What changes outside /opt: the systemd-boot entry's options line gets QUIET_ARGS (a copy of each entry goes to
# BACKUP first), getty@tty1 is disabled, ecocapture-splash.service is enabled. ssh, adb and the serial console
# (ttyMSM0) are not touched. Acquisition, recording and RCP are not touched.
set -eu
SRC=/home/arduino/RaceCapture-UNOQ
DEST=/opt/logger-v2-racecapture
ENTRIES=/boot/efi/loader/entries
BACKUP=/root/boot-entries-before-splash
# quiet: no kernel/systemd messages; loglevel=3: errors only; no blinking cursor on the text console
QUIET_ARGS="quiet loglevel=3 vt.global_cursor_default=0"

if [ "${1:-}" = --undo ]; then
    for entry in "$ENTRIES"/*.conf; do
        sed -i "/^options /s/ $QUIET_ARGS//" "$entry"
    done
    systemctl disable ecocapture-splash.service || true
    systemctl enable getty@tty1.service
    grep -h '^options ' "$ENTRIES"/*.conf
    exit 0
fi

install -m 755 "$SRC/boot_splash.py" "$DEST/"
[ -e "$SRC/boot_logo.png" ] && install -m 644 "$SRC/boot_logo.png" "$DEST/"
install -m 644 "$SRC/ecocapture-splash.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable ecocapture-splash.service

install -d -m 700 "$BACKUP"
for entry in "$ENTRIES"/*.conf; do
    grep -q "^options .* $QUIET_ARGS" "$entry" && continue
    [ -e "$BACKUP/$(basename "$entry")" ] || cp -p "$entry" "$BACKUP/"
    sed -i "/^options /s/\$/ $QUIET_ARGS/" "$entry"
done
systemctl disable getty@tty1.service
grep -h '^options ' "$ENTRIES"/*.conf
