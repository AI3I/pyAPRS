#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=deploy/lib.sh
. "$SCRIPT_DIR/lib.sh"

DOMAIN="${1:-pyaprs.ai3i.net}"

printf 'pyAPRS doctor\n'
printf '=================\n'
printf 'host             : %s\n' "$(hostname -f 2>/dev/null || hostname)"
printf 'domain           : %s\n' "$DOMAIN"
printf 'app_dir          : %s\n' "$PYAPRS_APP_DIR"
printf 'service          : %s\n' "$(systemctl is-active "$PYAPRS_SERVICE_NAME" 2>/dev/null || true)"
printf 'nginx            : %s\n' "$(systemctl is-active nginx 2>/dev/null || true)"
printf 'python           : %s\n' "$("$PYAPRS_PYTHON_LINK" --version 2>/dev/null || true)"

printf '\nLocal listeners (SysOp console, public pages):\n'
PYTHONPATH="$PYAPRS_APP_DIR/src" "$PYAPRS_PYTHON_LINK" "$PYAPRS_APP_DIR/deploy/runtime_health.py" --config "$PYAPRS_CONFIG_DEST" || true
printf '\n\nPublic HTTP(S) health:\n'
curl -fsS "https://${DOMAIN}/api/health" || curl -fsS "http://${DOMAIN}/api/health" || true
printf '\n\nnginx config:\n'
nginx -t

if command -v certbot >/dev/null 2>&1; then
  printf '\nCertificates:\n'
  certbot certificates 2>/dev/null | sed -n '1,120p'
fi
