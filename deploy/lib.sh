#!/usr/bin/env bash
# Shared deployment functions for pyReporter.

PYREPORTER_USER="${PYREPORTER_USER:-pyreporter}"
PYREPORTER_GROUP="${PYREPORTER_GROUP:-$PYREPORTER_USER}"
PYREPORTER_APP_DIR="${PYREPORTER_APP_DIR:-/opt/pyReporter}"
PYREPORTER_SERVICE_NAME="${PYREPORTER_SERVICE_NAME:-pyreporter.service}"
PYREPORTER_SYSTEMD_DIR="${PYREPORTER_SYSTEMD_DIR:-/etc/systemd/system}"
PYREPORTER_CONFIG_SRC="${PYREPORTER_CONFIG_SRC:-config/pyreporter.toml}"
PYREPORTER_CONFIG_DEST="${PYREPORTER_CONFIG_DEST:-$PYREPORTER_APP_DIR/config/pyreporter.toml}"
PYREPORTER_PYTHON_LINK="${PYREPORTER_PYTHON_LINK:-/usr/local/bin/pyreporter-python}"
PYREPORTER_PKG_AUTO_INSTALL="${PYREPORTER_PKG_AUTO_INSTALL:-1}"
PYREPORTER_CONFIG_BACKUP_DIR="${PYREPORTER_CONFIG_BACKUP_DIR:-$PYREPORTER_APP_DIR/config/backups}"
PYREPORTER_LOGROTATE_DIR="${PYREPORTER_LOGROTATE_DIR:-/etc/logrotate.d}"
PYREPORTER_ADMIN_BOOTSTRAP_NOTE="${PYREPORTER_ADMIN_BOOTSTRAP_NOTE:-/root/pyreporter-initial-sysop.txt}"

repo_root() {
  local src
  src="${BASH_SOURCE[0]}"
  while [ -h "$src" ]; do
    src="$(readlink "$src")"
  done
  cd "$(dirname "$src")/.." && pwd
}

log() { printf '[pyreporter] %s\n' "$*"; }
die() { printf '[pyreporter] ERROR: %s\n' "$*" >&2; exit 1; }

require_root() {
  [ "$(id -u)" -eq 0 ] || die "run as root"
}

pkg_manager() {
  if command -v apt-get >/dev/null 2>&1; then printf 'apt'; return; fi
  if command -v dnf >/dev/null 2>&1; then printf 'dnf'; return; fi
  if command -v yum >/dev/null 2>&1; then printf 'yum'; return; fi
  return 1
}

install_packages() {
  [ "$PYREPORTER_PKG_AUTO_INSTALL" = "1" ] || return 0
  [ "$#" -gt 0 ] || return 0
  local mgr missing=()
  mgr="$(pkg_manager)" || die "no supported package manager found"
  case "$mgr" in
    apt)
      for pkg in "$@"; do
        dpkg-query -W -f='${Status}' "$pkg" 2>/dev/null | grep -q "install ok installed" || missing+=("$pkg")
      done
      [ "${#missing[@]}" -eq 0 ] && return 0
      export DEBIAN_FRONTEND=noninteractive
      apt-get update
      apt-get install -y "${missing[@]}"
      ;;
    dnf) dnf install -y --setopt=install_weak_deps=False "$@" ;;
    yum) yum install -y "$@" ;;
  esac
}

ensure_base_packages() {
  case "$(pkg_manager)" in
    apt) install_packages rsync python3 ca-certificates curl ;;
    dnf|yum) install_packages rsync python3 ca-certificates curl policycoreutils ;;
  esac
}

python_version_ok() {
  local bin="$1"
  [ -x "$bin" ] || return 1
  "$bin" -c 'import sys; raise SystemExit(0 if sys.version_info >= (3, 10) else 1)' >/dev/null 2>&1
}

selected_python_bin() {
  for bin in \
    /usr/bin/python3.13 /usr/bin/python3.12 /usr/bin/python3.11 /usr/bin/python3.10 \
    /usr/local/bin/python3.13 /usr/local/bin/python3.12 /usr/local/bin/python3.11 \
    /usr/local/bin/python3.10 /usr/bin/python3
  do
    python_version_ok "$bin" && printf '%s' "$bin" && return 0
  done
  return 1
}

ensure_supported_python() {
  local current
  current="$(selected_python_bin)" || die "Python 3.10+ is required"
  ln -sf "$current" "$PYREPORTER_PYTHON_LINK"
}

ensure_group() {
  getent group "$PYREPORTER_GROUP" >/dev/null || groupadd --system "$PYREPORTER_GROUP"
}

ensure_user() {
  if ! id -u "$PYREPORTER_USER" >/dev/null 2>&1; then
    useradd --system --home-dir "$PYREPORTER_APP_DIR" --gid "$PYREPORTER_GROUP" --shell /usr/sbin/nologin "$PYREPORTER_USER"
  fi
}

ensure_rf_membership() {
  for group in dialout audio lock; do
    getent group "$group" >/dev/null 2>&1 && usermod -aG "$group" "$PYREPORTER_USER" || true
  done
}

ensure_layout() {
  install -d -o "$PYREPORTER_USER" -g "$PYREPORTER_GROUP" "$PYREPORTER_APP_DIR"
  install -d -o "$PYREPORTER_USER" -g "$PYREPORTER_GROUP" "$PYREPORTER_APP_DIR/config"
  install -d -o "$PYREPORTER_USER" -g "$PYREPORTER_GROUP" "$PYREPORTER_APP_DIR/data"
  install -d -o "$PYREPORTER_USER" -g "$PYREPORTER_GROUP" "$PYREPORTER_APP_DIR/logs"
  install -d -o "$PYREPORTER_USER" -g "$PYREPORTER_GROUP" -m 0750 /var/log/pyreporter
}

sync_tree() {
  local root
  root="$(repo_root)"
  rsync -a --delete \
    --exclude '.git/' \
    --exclude '.pytest_cache/' \
    --exclude '__pycache__/' \
    --exclude '*.pyc' \
    --exclude 'config/pyreporter.toml' \
    --exclude 'data/' \
    --exclude 'logs/' \
    "$root"/ "$PYREPORTER_APP_DIR"/
  chown -R "$PYREPORTER_USER:$PYREPORTER_GROUP" "$PYREPORTER_APP_DIR"
}

backup_config_if_present() {
  [ -f "$PYREPORTER_CONFIG_DEST" ] || return 0
  local stamp dest
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  dest="$PYREPORTER_CONFIG_BACKUP_DIR/$stamp"
  install -d -o "$PYREPORTER_USER" -g "$PYREPORTER_GROUP" -m 0750 "$dest"
  install -o "$PYREPORTER_USER" -g "$PYREPORTER_GROUP" -m 0640 "$PYREPORTER_CONFIG_DEST" "$dest/pyreporter.toml"
  log "config backup created at $dest"
}

install_config_if_missing() {
  local root
  root="$(repo_root)"
  if [ ! -f "$PYREPORTER_CONFIG_DEST" ]; then
    install -o "$PYREPORTER_USER" -g "$PYREPORTER_GROUP" -m 0640 "$root/$PYREPORTER_CONFIG_SRC" "$PYREPORTER_CONFIG_DEST"
  fi
}

ensure_admin_credentials() {
  [ -f "$PYREPORTER_CONFIG_DEST" ] || return 0
  if grep -Eq '^\[users\]' "$PYREPORTER_CONFIG_DEST"; then
    return 0
  fi
  grep -Eq '^[[:space:]]*admin_user[[:space:]]*=' "$PYREPORTER_CONFIG_DEST" || \
    printf '\nadmin_user = "SYSOP"\n' >>"$PYREPORTER_CONFIG_DEST"
  grep -Eq '^[[:space:]]*admin_password_hash[[:space:]]*=' "$PYREPORTER_CONFIG_DEST" || \
    printf 'admin_password_hash = ""\n' >>"$PYREPORTER_CONFIG_DEST"

  if grep -Eq '^[[:space:]]*admin_password_hash[[:space:]]*=[[:space:]]*""[[:space:]]*$' "$PYREPORTER_CONFIG_DEST"; then
    local password password_hash
    password="$(cd "$PYREPORTER_APP_DIR" && PYTHONPATH=src "$PYREPORTER_PYTHON_LINK" -m pyreporter.cli generate-admin-password)"
    password_hash="$(cd "$PYREPORTER_APP_DIR" && PYTHONPATH=src "$PYREPORTER_PYTHON_LINK" -m pyreporter.cli hash-password "$password")"
    sed -i 's|^[[:space:]]*admin_user[[:space:]]*=.*|admin_user = "SYSOP"|' "$PYREPORTER_CONFIG_DEST"
    sed -i "s|^[[:space:]]*admin_password_hash[[:space:]]*=.*|admin_password_hash = \"$password_hash\"|" "$PYREPORTER_CONFIG_DEST"
    cat >>"$PYREPORTER_CONFIG_DEST" <<EOF

[users]
"SYSOP" = "$password_hash"
EOF
    chown "$PYREPORTER_USER:$PYREPORTER_GROUP" "$PYREPORTER_CONFIG_DEST"
    chmod 0640 "$PYREPORTER_CONFIG_DEST"
    cat >"$PYREPORTER_ADMIN_BOOTSTRAP_NOTE" <<EOF
pyReporter Initial System Operator Credentials

URL       : https://pyreporter.ai3i.net/sysop
User      : SYSOP
Password  : $password

Use these credentials to log into the pyReporter SysOp console.
This is a bootstrap account. It is not rewritten when additional users exist.
EOF
    chmod 0600 "$PYREPORTER_ADMIN_BOOTSTRAP_NOTE"
    log "generated SYSOP bootstrap credentials at $PYREPORTER_ADMIN_BOOTSTRAP_NOTE"
  fi
}

install_or_refresh_service() {
  local root
  root="$(repo_root)"
  install -o root -g root -m 0644 "$root/deploy/systemd/pyreporter.service" "$PYREPORTER_SYSTEMD_DIR/$PYREPORTER_SERVICE_NAME"
  systemctl daemon-reload
}

install_or_refresh_logrotate() {
  local root
  root="$(repo_root)"
  install -d -m 0755 "$PYREPORTER_LOGROTATE_DIR"
  install -o root -g root -m 0644 "$root/deploy/logrotate/pyreporter" "$PYREPORTER_LOGROTATE_DIR/pyreporter"
}

enable_service() {
  systemctl enable "$PYREPORTER_SERVICE_NAME" >/dev/null
}

service_is_active() {
  systemctl is-active --quiet "$PYREPORTER_SERVICE_NAME"
}

restart_service_hard() {
  service_is_active && { systemctl kill -s SIGKILL "$PYREPORTER_SERVICE_NAME" || true; sleep 1; }
  systemctl start "$PYREPORTER_SERVICE_NAME"
}

stop_service() {
  systemctl stop "$PYREPORTER_SERVICE_NAME" >/dev/null 2>&1 || true
}

disable_service() {
  systemctl disable "$PYREPORTER_SERVICE_NAME" >/dev/null 2>&1 || true
}

wait_for_systemd_active() {
  local unit="$1" timeout="${2:-30}" start now state
  start="$(date +%s)"
  while true; do
    state="$(systemctl is-active "$unit" 2>/dev/null || true)"
    [ "$state" = "active" ] && return 0
    case "$state" in failed|inactive|deactivating) return 1 ;; esac
    now="$(date +%s)"
    [ $((now - start)) -ge "$timeout" ] && return 1
    sleep 1
  done
}

install_or_repair_all() {
  require_root
  ensure_base_packages
  ensure_supported_python
  ensure_group
  ensure_user
  ensure_rf_membership
  ensure_layout
  backup_config_if_present
  sync_tree
  install_config_if_missing
  ensure_admin_credentials
  install_or_refresh_service
  install_or_refresh_logrotate
  enable_service
  restart_service_hard
  wait_for_systemd_active "$PYREPORTER_SERVICE_NAME" 45 || die "service failed to start"
}
