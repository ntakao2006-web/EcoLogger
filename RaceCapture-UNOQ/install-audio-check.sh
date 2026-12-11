#!/bin/sh
# Run as root on the UNO Q: installs the check that the monitor's sound card is there after every start
# (audio_card_check.py, SP-12-3). Runs it once now; with the card already there it changes nothing.
# Undo: systemctl disable --now ecocapture-audio-check.service; rm /etc/systemd/system/ecocapture-audio-check.service
set -eu
SRC=/home/arduino/RaceCapture-UNOQ
DEST=/opt/logger-v2-racecapture
install -d "$DEST"
install -m 755 "$SRC/audio_card_check.py" "$DEST/"
install -m 644 "$SRC/ecocapture-audio-check.service" /etc/systemd/system/
systemctl daemon-reload
systemctl enable ecocapture-audio-check.service
systemctl restart ecocapture-audio-check.service
cat /run/ecocapture-audio.json; echo
