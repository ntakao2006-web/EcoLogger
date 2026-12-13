#!/bin/sh
# Run as root on the UNO Q, before install-dash.sh: the HDMI screen the DASH draws on (Xorg :2,
# ecologger-display.service) and the watch that sets the HDMI mode again after a dock reset
# (display_watch.sh, ecologger-display-watch.service). Replaces the display half of the RaceCapture app's
# install.sh (archive/racecapture_app/, 2026-12-13, SP-7-3).
#   install-display.sh             put it in place
#   install-display.sh --migrate   also take the RaceCapture app off a logger that still has it: stop and
#                                  disable its units and move them, /opt/racecapture and the app's files in
#                                  /opt/logger-v2-racecapture into MOVED (nothing is deleted)
# Acquisition, recording and LTE are not touched. The screen goes dark for a few seconds while Xorg restarts.
set -eu
SRC=/home/arduino/RaceCapture-UNOQ
DEST=/opt/logger-v2-racecapture
UNITS=/etc/systemd/system
MOVED=/home/arduino/racecapture_app_removed_$(date +%Y%m%d)
# The RaceCapture app, its RCP converter, its VNC/noVNC screen and the touch admin window (ecocapture-native)
OLD_UNITS="racecapture-touch racecapture-app racecapture-web racecapture-vnc ecocapture-native logger-v2-rcp racecapture-display"
OLD_FILES="rcp_bridge.py launch.sh fit_window.py touch_launcher.py display_transport.sh display_load_control.py
configure_hdmi_profile.py ecocapture-native web launch.sh.before-20261003-touch rcp_bridge.py.bak-20261103-before-defivolt"

install -d -m 755 "$DEST"
install -m 644 "$SRC/xorg.conf" "$DEST/"
install -m 755 "$SRC/hdmi_display.py" "$SRC/display_watch.sh" "$DEST/"
install -m 644 "$SRC/ecologger-display.service" "$SRC/ecologger-display-watch.service" "$UNITS/"

if [ "${1:-}" = --migrate ]; then
    install -d -m 755 "$MOVED/units" "$MOVED/opt"
    for unit in $OLD_UNITS; do
        systemctl disable --now "$unit.service" 2>/dev/null || true
        [ -e "$UNITS/$unit.service" ] && mv "$UNITS/$unit.service" "$MOVED/units/"
    done
    [ -e /opt/racecapture ] && mv /opt/racecapture "$MOVED/opt/"
    for name in $OLD_FILES; do
        [ -e "$DEST/$name" ] && mv "$DEST/$name" "$MOVED/opt/"
    done
    chown -R arduino:arduino "$MOVED"
fi

systemctl daemon-reload
systemctl enable ecologger-display.service ecologger-display-watch.service
systemctl start ecologger-display.service
systemctl restart ecologger-display-watch.service
