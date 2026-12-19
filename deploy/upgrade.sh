#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=deploy/lib.sh
. "$SCRIPT_DIR/lib.sh"

log "upgrading pyReporter in $PYREPORTER_APP_DIR"
install_or_repair_all
log "upgrade complete"
