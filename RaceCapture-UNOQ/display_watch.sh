#!/bin/sh
# Sets the HDMI mode again (hdmi_display.py) when the monitor or the dock comes back, so the DASH is seen
# without anyone touching the logger (SP-7-4). Runs as ecologger-display-watch.service.
# Until 2026-12-13 this was display_transport.sh, which also put the screen on VNC/noVNC for the RaceCapture
# app while no HDMI was connected; that half went with the app (SP-7-3, archive/racecapture_app/).
set -eu

# The paths, the mode setter and the tick can be moved for test_display_mitigation.py; the UNO Q uses the defaults.
STATUS=${LOGGER_V2_DP_STATUS:-/sys/class/drm/card0-DP-1/status}
DOCK=${LOGGER_V2_DOCK_USB:-/sys/bus/usb/devices/1-1}
HDMI_SET=${LOGGER_V2_HDMI_SET:-/usr/bin/python3 /opt/logger-v2-racecapture/hdmi_display.py}
TICK=${LOGGER_V2_DISPLAY_TICK:-1}
last_state=
stable_state=
stable_count=0
dock_seen=
reset_seen=
calm=0

# A dock that resets (its cable out for a second or two, 2026-12-12) takes the HDMI away for about 2 s and its USB
# hub (the UNO Q's root port, 1-1) for about 4 s, then both come back by themselves. Xorg keeps the mode it had,
# so the monitor stays dark until the output is cycled (hdmi_display.py). The loop below looks only every 3 s and
# drops a single sample as a glitch, so it missed that reset; sample() looks at both every tick in between.
# With nothing ever on the root port (booted on a PC, the USB-C in device mode) the USB half never fires.
sample() {
    raw=$(cat "$STATUS" 2>/dev/null) || raw=disconnected
    if [ -e "$DOCK" ]; then
        dock_seen=1
    elif [ -n "$dock_seen" ]; then
        reset_seen=1
    fi
    if [ "$raw" = connected ]; then
        calm=$((calm + 1))
    else
        calm=0
        reset_seen=1
    fi
}

nap() {
    n=$1
    while [ "$n" -gt 0 ]; do
        sleep "$TICK"
        sample
        n=$((n - 1))
    done
}

while :; do
    state=$(cat "$STATUS" 2>/dev/null) || state=disconnected
    sample

    if [ "$state" = "$stable_state" ]; then
        stable_count=$((stable_count + 1))
    else
        stable_state=$state
        stable_count=1
    fi
    # Ignore one-sample HDMI hotplug glitches.
    if [ "$stable_count" -lt 2 ]; then
        nap 2
        continue
    fi

    if [ "$state" = connected ]; then
        if { [ -n "$dock_seen" ] && [ ! -e "$DOCK" ]; } || [ "$calm" -lt 2 ]; then
            :  # the dock is still coming back: set the mode once it is all there and the HDMI has held 2 ticks
        elif [ "$last_state" != connected ] || [ -n "$reset_seen" ]; then
            reset_seen=
            DISPLAY=:2 $HDMI_SET >/dev/null 2>&1 || true
        fi
    fi
    last_state=$state
    nap 3
done
