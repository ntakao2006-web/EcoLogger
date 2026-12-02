#!/bin/sh
# Put the LTE reconnect change (2026-12-03, socket reopen on a warm modem) into the UNO Q's
# EcoCapture. Run from the PC (Git Bash) in the repository root, with `ssh unoq` working.
#   sh tools/dev/lte_reconnect/install.sh
# Keeps the files it replaces in ~/EcoCapture-Web/.bak-reopen-<time>/ and the running image as
# ecocapture-web:pre-reopen-<time>, then runs deploy.sh (builds, runs every test, restarts; ~5 min,
# the log is /tmp/deploy_reopen.log on the unit). To go back: rollback.sh <time>.
set -eu
FILES="sim7070.py podium.py server.py test_podium.py test_server.py"
cd "$(dirname "$0")/../../../EcoCapture-Web"
for f in $FILES; do scp -q "$f" "unoq:/tmp/reopen_$f"; done
ssh unoq "set -e; T=\$(date +%Y%m%d-%H%M%S); B=~/EcoCapture-Web/.bak-reopen-\$T; mkdir -p \$B; cd ~/EcoCapture-Web
  cp -p $FILES \$B/; docker tag ecocapture-web:0.2.0 ecocapture-web:pre-reopen-\$T
  for f in $FILES; do mv /tmp/reopen_\$f \$f; done
  sha256sum $FILES | cut -c1-16
  setsid nohup sh ./deploy.sh > /tmp/deploy_reopen.log 2>&1 < /dev/null &
  echo \"backup: \$B  image: ecocapture-web:pre-reopen-\$T  (rollback.sh \$T)\""
