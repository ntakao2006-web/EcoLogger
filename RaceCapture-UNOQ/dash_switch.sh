#!/bin/sh
# The EcoCapture DASH on the HDMI screen: start it (and, with --boot, at every power-on too), or say how it is.
# Until 2026-12-13 this also switched to the RaceCapture app, which is gone (SP-7-3, archive/racecapture_app/).
# Logging is not touched.
#   dash_switch.sh dash [--boot]   --boot: also what comes up at the next power-on
#   dash_switch.sh status
# Runs as arduino through ecocapture-dash.sudoers (install-dash.sh puts it in place).
set -eu
SYSTEMCTL="sudo -n /usr/bin/systemctl"
[ "$(id -u)" = 0 ] && SYSTEMCTL=/usr/bin/systemctl
case "${1:-status}" in
dash)
    if [ "${2:-}" = --boot ]; then
        $SYSTEMCTL enable ecocapture-dash.service
    fi
    $SYSTEMCTL start ecocapture-dash.service
    ;;
status) ;;
*)
    echo "usage: $0 dash [--boot] | status" >&2
    exit 2
    ;;
esac
echo "ecocapture-dash: $(systemctl is-active ecocapture-dash.service || true) (power-on: $(systemctl is-enabled ecocapture-dash.service 2>/dev/null || true))"
