#!/usr/bin/env bash
# Shared deployment functions for pyAPRS.

PYAPRS_USER="${PYAPRS_USER:-pyaprs}"
PYAPRS_GROUP="${PYAPRS_GROUP:-$PYAPRS_USER}"
PYAPRS_APP_DIR="${PYAPRS_APP_DIR:-/opt/pyAPRS}"
PYAPRS_SERVICE_NAME="${PYAPRS_SERVICE_NAME:-pyaprs.service}"
PYAPRS_SYSTEMD_DIR="${PYAPRS_SYSTEMD_DIR:-/etc/systemd/system}"
PYAPRS_CONFIG_SRC="${PYAPRS_CONFIG_SRC:-config/pyaprs.toml}"
PYAPRS_CONFIG_DEST="${PYAPRS_CONFIG_DEST:-$PYAPRS_APP_DIR/config/pyaprs.toml}"
PYAPRS_PYTHON_LINK="${PYAPRS_PYTHON_LINK:-/usr/local/bin/pyaprs-python}"
PYAPRS_PKG_AUTO_INSTALL="${PYAPRS_PKG_AUTO_INSTALL:-1}"
PYAPRS_CONFIG_BACKUP_DIR="${PYAPRS_CONFIG_BACKUP_DIR:-$PYAPRS_APP_DIR/config/backups}"
PYAPRS_LOGROTATE_DIR="${PYAPRS_LOGROTATE_DIR:-/etc/logrotate.d}"
PYAPRS_ADMIN_BOOTSTRAP_NOTE="${PYAPRS_ADMIN_BOOTSTRAP_NOTE:-/root/pyaprs-initial-sysop.txt}"

repo_root() {
  local src
  src="${BASH_SOURCE[0]}"
  while [ -h "$src" ]; do
    src="$(readlink "$src")"
  done
  cd "$(dirname "$src")/.." && pwd
}

log() { printf '[pyaprs] %s\n' "$*"; }
die() { printf '[pyaprs] ERROR: %s\n' "$*" >&2; exit 1; }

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
  [ "$PYAPRS_PKG_AUTO_INSTALL" = "1" ] || return 0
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
  ln -sf "$current" "$PYAPRS_PYTHON_LINK"
}

ensure_group() {
  getent group "$PYAPRS_GROUP" >/dev/null || groupadd --system "$PYAPRS_GROUP"
}

ensure_user() {
  if ! id -u "$PYAPRS_USER" >/dev/null 2>&1; then
    useradd --system --home-dir "$PYAPRS_APP_DIR" --gid "$PYAPRS_GROUP" --shell /usr/sbin/nologin "$PYAPRS_USER"
  fi
}

ensure_rf_membership() {
  for group in dialout audio lock; do
    getent group "$group" >/dev/null 2>&1 && usermod -aG "$group" "$PYAPRS_USER" || true
  done
  ensure_pi_firmware_access
}

# Raspberry Pi: telemetry reads core voltage / throttling through vcgencmd, which
# needs /dev/vcio. Raspberry Pi OS gives the video group access; plain Debian
# leaves it root-only, so add the same rule there.
ensure_pi_firmware_access() {
  grep -qs "Raspberry Pi" /sys/firmware/devicetree/base/model 2>/dev/null || return 0
  getent group video >/dev/null 2>&1 || return 0
  usermod -aG video "$PYAPRS_USER" || true
  if [ -e /dev/vcio ] && [ ! -e /etc/udev/rules.d/99-pyaprs-vcio.rules ] \
     && ! grep -qs 'vcio' /lib/udev/rules.d/*raspberrypi* /etc/udev/rules.d/*raspberrypi* 2>/dev/null; then
    printf '%s\n' 'KERNEL=="vcio", GROUP="video", MODE="0660"' > /etc/udev/rules.d/99-pyaprs-vcio.rules
    udevadm control --reload-rules 2>/dev/null || true
    udevadm trigger --name-match=vcio 2>/dev/null || true
  fi
}

ensure_layout() {
  install -d -o "$PYAPRS_USER" -g "$PYAPRS_GROUP" "$PYAPRS_APP_DIR"
  install -d -o "$PYAPRS_USER" -g "$PYAPRS_GROUP" "$PYAPRS_APP_DIR/config"
  install -d -o "$PYAPRS_USER" -g "$PYAPRS_GROUP" "$PYAPRS_APP_DIR/data"
  install -d -o "$PYAPRS_USER" -g "$PYAPRS_GROUP" "$PYAPRS_APP_DIR/logs"
  install -d -o "$PYAPRS_USER" -g "$PYAPRS_GROUP" -m 0750 /var/log/pyaprs
}

sync_tree() {
  local root
  root="$(repo_root)"
  rsync -a --delete \
    --exclude '.git/' \
    --exclude '.pytest_cache/' \
    --exclude '__pycache__/' \
    --exclude '*.pyc' \
    --exclude 'config/pyaprs.toml' \
    --exclude 'direwolf.conf' \
    --exclude '*.bkp' \
    --exclude '*.bkp-*' \
    --exclude 'data/' \
    --exclude 'logs/' \
    "$root"/ "$PYAPRS_APP_DIR"/
  chown -R "$PYAPRS_USER:$PYAPRS_GROUP" "$PYAPRS_APP_DIR"
}

backup_config_if_present() {
  [ -f "$PYAPRS_CONFIG_DEST" ] || return 0
  local stamp dest
  stamp="$(date -u +%Y%m%dT%H%M%SZ)"
  dest="$PYAPRS_CONFIG_BACKUP_DIR/$stamp"
  install -d -o "$PYAPRS_USER" -g "$PYAPRS_GROUP" -m 0750 "$dest"
  install -o "$PYAPRS_USER" -g "$PYAPRS_GROUP" -m 0640 "$PYAPRS_CONFIG_DEST" "$dest/pyaprs.toml"
  log "config backup created at $dest"
}

install_config_if_missing() {
  local root
  root="$(repo_root)"
  if [ ! -f "$PYAPRS_CONFIG_DEST" ]; then
    install -o "$PYAPRS_USER" -g "$PYAPRS_GROUP" -m 0640 "$root/$PYAPRS_CONFIG_SRC" "$PYAPRS_CONFIG_DEST"
  fi
}

ensure_admin_credentials() {
  [ -f "$PYAPRS_CONFIG_DEST" ] || return 0
  if grep -Eq '^\[users\]' "$PYAPRS_CONFIG_DEST"; then
    return 0
  fi
  grep -Eq '^[[:space:]]*admin_user[[:space:]]*=' "$PYAPRS_CONFIG_DEST" || \
    printf '\nadmin_user = "SYSOP"\n' >>"$PYAPRS_CONFIG_DEST"
  grep -Eq '^[[:space:]]*admin_password_hash[[:space:]]*=' "$PYAPRS_CONFIG_DEST" || \
    printf 'admin_password_hash = ""\n' >>"$PYAPRS_CONFIG_DEST"

  if grep -Eq '^[[:space:]]*admin_password_hash[[:space:]]*=[[:space:]]*""[[:space:]]*$' "$PYAPRS_CONFIG_DEST"; then
    local password password_hash
    password="$(cd "$PYAPRS_APP_DIR" && PYTHONPATH=src "$PYAPRS_PYTHON_LINK" -m pyaprs.cli generate-admin-password)"
    password_hash="$(cd "$PYAPRS_APP_DIR" && PYTHONPATH=src "$PYAPRS_PYTHON_LINK" -m pyaprs.cli hash-password "$password")"
    sed -i 's|^[[:space:]]*admin_user[[:space:]]*=.*|admin_user = "SYSOP"|' "$PYAPRS_CONFIG_DEST"
    sed -i "s|^[[:space:]]*admin_password_hash[[:space:]]*=.*|admin_password_hash = \"$password_hash\"|" "$PYAPRS_CONFIG_DEST"
    cat >>"$PYAPRS_CONFIG_DEST" <<EOF

[users]
"SYSOP" = "$password_hash"
EOF
    chown "$PYAPRS_USER:$PYAPRS_GROUP" "$PYAPRS_CONFIG_DEST"
    chmod 0640 "$PYAPRS_CONFIG_DEST"
    cat >"$PYAPRS_ADMIN_BOOTSTRAP_NOTE" <<EOF
pyAPRS Initial System Operator Credentials

URL       : https://pyaprs.ai3i.net/sysop
User      : SYSOP
Password  : $password

Use these credentials to log into the pyAPRS SysOp console.
This is a bootstrap account. It is not rewritten when additional users exist.
EOF
    chmod 0600 "$PYAPRS_ADMIN_BOOTSTRAP_NOTE"
    log "generated SYSOP bootstrap credentials at $PYAPRS_ADMIN_BOOTSTRAP_NOTE"
  fi
}

install_or_refresh_service() {
  local root
  root="$(repo_root)"
  install -o root -g root -m 0644 "$root/deploy/systemd/pyaprs.service" "$PYAPRS_SYSTEMD_DIR/$PYAPRS_SERVICE_NAME"
  systemctl daemon-reload
}

install_or_refresh_logrotate() {
  local root
  root="$(repo_root)"
  install -d -m 0755 "$PYAPRS_LOGROTATE_DIR"
  install -o root -g root -m 0644 "$root/deploy/logrotate/pyaprs" "$PYAPRS_LOGROTATE_DIR/pyaprs"
}

enable_service() {
  systemctl enable "$PYAPRS_SERVICE_NAME" >/dev/null
}

service_is_active() {
  systemctl is-active --quiet "$PYAPRS_SERVICE_NAME"
}

restart_service_hard() {
  service_is_active && { systemctl kill -s SIGKILL "$PYAPRS_SERVICE_NAME" || true; sleep 1; }
  systemctl start "$PYAPRS_SERVICE_NAME"
}

stop_service() {
  systemctl stop "$PYAPRS_SERVICE_NAME" >/dev/null 2>&1 || true
}

disable_service() {
  systemctl disable "$PYAPRS_SERVICE_NAME" >/dev/null 2>&1 || true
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
  wait_for_systemd_active "$PYAPRS_SERVICE_NAME" 45 || die "service failed to start"
}
