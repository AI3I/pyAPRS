#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=deploy/lib.sh
. "$SCRIPT_DIR/lib.sh"

DOMAIN="${1:-pyreporter.ai3i.net}"

printf 'pyReporter doctor\n'
printf '=================\n'
printf 'host             : %s\n' "$(hostname -f 2>/dev/null || hostname)"
printf 'domain           : %s\n' "$DOMAIN"
printf 'app_dir          : %s\n' "$PYREPORTER_APP_DIR"
printf 'service          : %s\n' "$(systemctl is-active "$PYREPORTER_SERVICE_NAME" 2>/dev/null || true)"
printf 'nginx            : %s\n' "$(systemctl is-active nginx 2>/dev/null || true)"
printf 'python           : %s\n' "$("$PYREPORTER_PYTHON_LINK" --version 2>/dev/null || true)"

printf '\nLocal service health:\n'
curl -fsS http://127.0.0.1:8090/api/health || true
printf '\n\nPublic HTTP(S) health:\n'
curl -fsS "https://${DOMAIN}/api/health" || curl -fsS "http://${DOMAIN}/api/health" || true
printf '\n\nnginx config:\n'
nginx -t

if command -v certbot >/dev/null 2>&1; then
  printf '\nCertificates:\n'
  certbot certificates 2>/dev/null | sed -n '1,120p'
fi
