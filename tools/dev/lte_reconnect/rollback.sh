#!/bin/sh
# Undo install.sh: put back the files kept in ~/EcoCapture-Web/.bak-reopen-<time>/ and rebuild.
#   sh tools/dev/lte_reconnect/rollback.sh 20261203-101500
# deploy.sh builds and tests again (~5 min, log /tmp/deploy_rollback.log on the unit).
set -eu
T=${1:?usage: rollback.sh <time printed by install.sh>}
ssh unoq "set -e; B=~/EcoCapture-Web/.bak-reopen-$T; test -d \$B; cd ~/EcoCapture-Web
  cp -p \$B/* .; sha256sum \$(ls \$B) | cut -c1-16
  setsid nohup sh ./deploy.sh > /tmp/deploy_rollback.log 2>&1 < /dev/null &
  echo 'deploy started (the image ecocapture-web:pre-reopen-$T is kept as well)'"
