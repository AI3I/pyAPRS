#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=deploy/lib.sh
. "$SCRIPT_DIR/lib.sh"

require_root
KEEP_DATA="${KEEP_DATA:-1}"
KEEP_CONFIG="${KEEP_CONFIG:-1}"

log "uninstalling pyReporter from $PYREPORTER_APP_DIR"
disable_service
stop_service
rm -f "$PYREPORTER_SYSTEMD_DIR/$PYREPORTER_SERVICE_NAME"
rm -f "$PYREPORTER_LOGROTATE_DIR/pyreporter"
rm -f /root/pyreporter-admin-token.txt
systemctl daemon-reload

if [ -d "$PYREPORTER_APP_DIR" ]; then
  if [ "$KEEP_DATA" = "1" ] || [ "$KEEP_CONFIG" = "1" ]; then
    tmp_keep="$(mktemp -d)"
    [ "$KEEP_DATA" = "1" ] && [ -d "$PYREPORTER_APP_DIR/data" ] && mv "$PYREPORTER_APP_DIR/data" "$tmp_keep/data"
    [ "$KEEP_CONFIG" = "1" ] && [ -d "$PYREPORTER_APP_DIR/config" ] && mv "$PYREPORTER_APP_DIR/config" "$tmp_keep/config"
    rm -rf "$PYREPORTER_APP_DIR"
    install -d -o "$PYREPORTER_USER" -g "$PYREPORTER_GROUP" "$PYREPORTER_APP_DIR"
    [ -d "$tmp_keep/data" ] && mv "$tmp_keep/data" "$PYREPORTER_APP_DIR/data"
    [ -d "$tmp_keep/config" ] && mv "$tmp_keep/config" "$PYREPORTER_APP_DIR/config"
    chown -R "$PYREPORTER_USER:$PYREPORTER_GROUP" "$PYREPORTER_APP_DIR"
    rmdir "$tmp_keep" 2>/dev/null || true
  else
    rm -rf "$PYREPORTER_APP_DIR"
  fi
fi

log "uninstall complete (KEEP_DATA=$KEEP_DATA KEEP_CONFIG=$KEEP_CONFIG)"
