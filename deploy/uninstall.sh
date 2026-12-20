#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=deploy/lib.sh
. "$SCRIPT_DIR/lib.sh"

require_root
KEEP_DATA="${KEEP_DATA:-1}"
KEEP_CONFIG="${KEEP_CONFIG:-1}"

log "uninstalling pyAPRS from $PYAPRS_APP_DIR"
disable_service
stop_service
systemctl disable --now "$PYAPRS_UPGRADE_PATH_NAME" >/dev/null 2>&1 || true
rm -f "$PYAPRS_SYSTEMD_DIR/$PYAPRS_SERVICE_NAME"
rm -f "$PYAPRS_SYSTEMD_DIR/$PYAPRS_UPGRADE_SERVICE_NAME" "$PYAPRS_SYSTEMD_DIR/$PYAPRS_UPGRADE_PATH_NAME"
rm -f "$PYAPRS_UPGRADE_SOURCE_CHECK"
rm -f "$PYAPRS_LOGROTATE_DIR/pyaprs"
rm -f /root/pyaprs-admin-token.txt
systemctl daemon-reload

if [ -d "$PYAPRS_APP_DIR" ]; then
  if [ "$KEEP_DATA" = "1" ] || [ "$KEEP_CONFIG" = "1" ]; then
    tmp_keep="$(mktemp -d)"
    [ "$KEEP_DATA" = "1" ] && [ -d "$PYAPRS_APP_DIR/data" ] && mv "$PYAPRS_APP_DIR/data" "$tmp_keep/data"
    [ "$KEEP_CONFIG" = "1" ] && [ -d "$PYAPRS_APP_DIR/config" ] && mv "$PYAPRS_APP_DIR/config" "$tmp_keep/config"
    rm -rf "$PYAPRS_APP_DIR"
    install -d -o "$PYAPRS_USER" -g "$PYAPRS_GROUP" "$PYAPRS_APP_DIR"
    [ -d "$tmp_keep/data" ] && mv "$tmp_keep/data" "$PYAPRS_APP_DIR/data"
    [ -d "$tmp_keep/config" ] && mv "$tmp_keep/config" "$PYAPRS_APP_DIR/config"
    chown -R "$PYAPRS_USER:$PYAPRS_GROUP" "$PYAPRS_APP_DIR"
    rmdir "$tmp_keep" 2>/dev/null || true
  else
    rm -rf "$PYAPRS_APP_DIR"
  fi
fi

log "uninstall complete (KEEP_DATA=$KEEP_DATA KEEP_CONFIG=$KEEP_CONFIG)"
