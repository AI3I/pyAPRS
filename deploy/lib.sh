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
  ensure_time_sync_packages
  ensure_radio_packages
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
  install_or_refresh_upgrade_units
  install_sa818_support
  install_or_refresh_logrotate
  enable_service
  enable_time_sync_service
  restart_service_hard
  wait_for_systemd_active "$PYAPRS_SERVICE_NAME" 45 || die "service failed to start"
  wait_for_runtime_ready 45 || { report_runtime_failure; die "the web listener failed its health check"; }
  write_deployment_state install
}

# ---------------------------------------------------------------------------
# Upgrades (same design as pyCluster): a root-owned git checkout in
# PYAPRS_SOURCE_ROOT, a console request picked up by pyaprs-upgrade.path, a
# backup before every upgrade, automatic restart of what was running if
# the upgrade fails, and a listener health check afterwards.
# ---------------------------------------------------------------------------
PYAPRS_SOURCE_ROOT="${PYAPRS_SOURCE_ROOT:-/usr/src/pyAPRS}"
PYAPRS_UPGRADE_SERVICE_NAME="${PYAPRS_UPGRADE_SERVICE_NAME:-pyaprs-upgrade.service}"
PYAPRS_UPGRADE_PATH_NAME="${PYAPRS_UPGRADE_PATH_NAME:-pyaprs-upgrade.path}"
PYAPRS_UPGRADE_SOURCE_CHECK="${PYAPRS_UPGRADE_SOURCE_CHECK:-/usr/local/libexec/pyaprs-check-upgrade-source}"
PYAPRS_BACKUP_DIR="${PYAPRS_BACKUP_DIR:-/root/pyaprs-backups}"
PYAPRS_BACKUP_KEEP="${PYAPRS_BACKUP_KEEP:-5}"
PYAPRS_DEPLOYMENT_STATE="${PYAPRS_DEPLOYMENT_STATE:-$PYAPRS_APP_DIR/data/deployment-state.toml}"

warn() { printf '[pyaprs] WARNING: %s\n' "$*" >&2; }

timestamp_utc() {
  date -u +%Y%m%d_%H%M%S
}

toml_string() {
  local value="$1"
  value="${value//\\/\\\\}"
  value="${value//\"/\\\"}"
  printf '%s' "$value"
}

# The git checkout console upgrades run from. A plain copy (no .git) used for
# a manual upgrade must not repoint the upgrade worker away from the checkout.
upgrade_source_root() {
  local root
  root="$(repo_root)"
  if [ -d "$root/.git" ]; then
    printf '%s' "$root"
  else
    printf '%s' "$PYAPRS_SOURCE_ROOT"
  fi
}

refresh_source_tags_best_effort() {
  local root
  root="$(repo_root)"
  [ -d "$root/.git" ] || return 0
  if git -c "safe.directory=$root" -C "$root" fetch --tags --prune --force origin >/dev/null 2>&1; then
    log "release tags refreshed from origin"
  else
    warn "release tags could not be refreshed; continuing with the existing checkout"
  fi
}

write_deployment_state() {
  local action="$1"
  local root version commit dirty tmp state_dir
  root="$(repo_root)"
  version="$(sed -nE 's/^__version__[[:space:]]*=[[:space:]]*"([^"]+)"/\1/p' "$root/src/pyaprs/__init__.py" | head -n 1)"
  commit="unknown"
  dirty="false"
  if [ -d "$root/.git" ]; then
    commit="$(git -c "safe.directory=$root" -C "$root" rev-parse HEAD 2>/dev/null || printf unknown)"
    [ -z "$(git -c "safe.directory=$root" -C "$root" status --porcelain 2>/dev/null)" ] || dirty="true"
  fi
  state_dir="$(dirname "$PYAPRS_DEPLOYMENT_STATE")"
  [ -d "$state_dir" ] || install -d -o "$PYAPRS_USER" -g "$PYAPRS_GROUP" "$state_dir"
  tmp="$(mktemp "${PYAPRS_DEPLOYMENT_STATE}.tmp.XXXXXX")"
  {
    printf 'schema = 1\n'
    printf 'action = "%s"\n' "$(toml_string "$action")"
    printf 'completed_utc = "%s"\n' "$(date -u --iso-8601=seconds)"
    printf 'version = "%s"\n' "$(toml_string "${version:-unknown}")"
    printf 'source_root = "%s"\n' "$(toml_string "$(upgrade_source_root)")"
    printf 'deployed_from = "%s"\n' "$(toml_string "$root")"
    printf 'source_commit = "%s"\n' "$(toml_string "$commit")"
    printf 'source_dirty = %s\n' "$dirty"
  } >"$tmp"
  chown "$PYAPRS_USER:$PYAPRS_GROUP" "$tmp"
  chmod 0640 "$tmp"
  mv -f "$tmp" "$PYAPRS_DEPLOYMENT_STATE"
  if [ "$action" = "upgrade" ]; then
    # A successful manual upgrade supersedes any failed/running console attempt.
    rm -f "$PYAPRS_APP_DIR/data/upgrade-status.json"
  fi
}

# config/, data/ and logs/ as they were before the upgrade; the newest
# PYAPRS_BACKUP_KEEP snapshots of each kind are kept.
backup_runtime_snapshot() {
  local label="$1"
  local archive parent base rel old
  local -a paths=()
  [ -d "$PYAPRS_APP_DIR" ] || return 0
  parent="$(dirname "$PYAPRS_APP_DIR")"
  base="$(basename "$PYAPRS_APP_DIR")"
  for rel in config data logs; do
    [ -e "$PYAPRS_APP_DIR/$rel" ] && paths+=("$base/$rel")
  done
  [ "${#paths[@]}" -gt 0 ] || return 0
  install -d -m 0700 "$PYAPRS_BACKUP_DIR"
  archive="$PYAPRS_BACKUP_DIR/${label}_$(timestamp_utc).tar.gz"
  tar -C "$parent" --exclude='*.tmp' -czf "$archive" "${paths[@]}"
  chmod 0600 "$archive" >/dev/null 2>&1 || true
  log "backup snapshot written to $archive"
  if [ "${PYAPRS_BACKUP_KEEP:-0}" -gt 0 ]; then
    ls -1t "$PYAPRS_BACKUP_DIR/${label}_"*.tar.gz 2>/dev/null | tail -n +$((PYAPRS_BACKUP_KEEP + 1)) | while read -r old; do
      rm -f -- "$old" && log "removed old backup $old"
    done
  fi
}

wait_for_runtime_ready() {
  local timeout="${1:-45}" root
  local -a extra=()
  root="$(repo_root)"
  (
    cd "$PYAPRS_APP_DIR" &&
    PYTHONPATH="$root/src" "$PYAPRS_PYTHON_LINK" "$root/deploy/runtime_health.py" \
      --config "$PYAPRS_CONFIG_DEST" --timeout "$timeout" "${extra[@]}"
  )
}

report_runtime_failure() {
  warn "runtime health verification failed; recent service state follows"
  systemctl --no-pager --full status "$PYAPRS_SERVICE_NAME" >&2 || true
  journalctl --no-pager -n 80 -u "$PYAPRS_SERVICE_NAME" >&2 || true
}

PYAPRS_MAINT_UNITS=("$PYAPRS_SERVICE_NAME")
PYAPRS_MAINT_WAS_ACTIVE=()

capture_maintenance_service_state() {
  local unit
  PYAPRS_MAINT_WAS_ACTIVE=()
  for unit in "${PYAPRS_MAINT_UNITS[@]}"; do
    systemctl is-active --quiet "$unit" && PYAPRS_MAINT_WAS_ACTIVE+=("$unit") || true
  done
}

restore_maintenance_service_state() {
  local rc=$? unit
  trap - EXIT INT TERM
  if [ "$rc" -ne 0 ]; then
    warn "maintenance failed; restoring services that were active before shutdown"
    for unit in "${PYAPRS_MAINT_WAS_ACTIVE[@]}"; do
      systemctl start "$unit" >/dev/null 2>&1 || true
    done
  fi
  exit "$rc"
}

arm_maintenance_failure_recovery() {
  capture_maintenance_service_state
  trap restore_maintenance_service_state EXIT
  trap 'exit 130' INT
  trap 'exit 143' TERM
}

disarm_maintenance_failure_recovery() {
  trap - EXIT INT TERM
}

# Root-only console upgrade worker: the web service may only drop a request
# file; the path unit starts the worker, which runs this upgrade as root.
install_or_refresh_upgrade_units() {
  local root src escaped_src escaped_app escaped_python unit target
  root="$(repo_root)"
  src="$(upgrade_source_root)"
  escaped_src="$(printf '%s' "$src" | sed 's/[\\&|]/\\&/g')"
  escaped_app="$(printf '%s' "$PYAPRS_APP_DIR" | sed 's/[\\&|]/\\&/g')"
  escaped_python="$(printf '%s' "$PYAPRS_PYTHON_LINK" | sed 's/[\\&|]/\\&/g')"
  install -d -o root -g root -m 0755 "$(dirname "$PYAPRS_UPGRADE_SOURCE_CHECK")"
  install -o root -g root -m 0755 "$root/deploy/check-upgrade-source.sh" "$PYAPRS_UPGRADE_SOURCE_CHECK"
  for unit in pyaprs-upgrade.service pyaprs-upgrade.path; do
    case "$unit" in
      pyaprs-upgrade.service) target="$PYAPRS_UPGRADE_SERVICE_NAME" ;;
      pyaprs-upgrade.path) target="$PYAPRS_UPGRADE_PATH_NAME" ;;
    esac
    install -o root -g root -m 0644 "$root/deploy/systemd/$unit" "$PYAPRS_SYSTEMD_DIR/$target"
    sed -i \
      -e "s|/usr/src/pyAPRS|$escaped_src|g" \
      -e "s|/opt/pyAPRS|$escaped_app|g" \
      -e "s|/usr/local/bin/pyaprs-python|$escaped_python|g" \
      -e "s|/usr/local/libexec/pyaprs-check-upgrade-source|$PYAPRS_UPGRADE_SOURCE_CHECK|g" \
      -e "s|pyaprs-upgrade.service|$PYAPRS_UPGRADE_SERVICE_NAME|g" \
      -e "s|--owner pyaprs:pyaprs|--owner $PYAPRS_USER:$PYAPRS_GROUP|g" \
      "$PYAPRS_SYSTEMD_DIR/$target"
  done
  systemctl daemon-reload
  systemctl enable --now "$PYAPRS_UPGRADE_PATH_NAME" >/dev/null
}

os_release_value() {
  local key="$1"
  [ -r /etc/os-release ] || return 0
  sed -nE "s/^${key}=\"?([^\"]*)\"?$/\1/p" /etc/os-release | head -n 1
}

os_id() {
  os_release_value ID
}

is_interactive_tty() {
  [ -t 0 ] && [ -t 1 ]
}

prompt_yes_no() {
  local prompt="$1" default="${2:-}" answer="" hint=""
  case "$default" in
    y|Y|yes|YES) hint=" [Y/n]" ;;
    n|N|no|NO) hint=" [y/N]" ;;
    *) hint=" [y/n]" ;;
  esac
  while true; do
    printf '%s%s ' "$prompt" "$hint"
    IFS= read -r answer || return 1
    answer="${answer:-$default}"
    case "${answer,,}" in
      y|yes) return 0 ;;
      n|no) return 1 ;;
    esac
  done
}

prompt_value() {
  local prompt="$1" default="${2:-}" answer=""
  if [ -n "$default" ]; then
    printf '%s [%s] ' "$prompt" "$default" >&2
  else
    printf '%s ' "$prompt" >&2
  fi
  IFS= read -r answer || return 1
  printf '%s' "${answer:-$default}"
}

# Offered at the end of an interactive install; never runs unattended.
maybe_run_setup_nginx() {
  local setup
  setup="$(repo_root)/deploy/setup-nginx.sh"
  [ -x "$setup" ] || return 0
  if ! is_interactive_tty; then
    log "web stays on its own port until you run deploy/setup-nginx.sh (optional: nginx on 80/443, /sysop/, TLS)"
    return 0
  fi
  if ! prompt_yes_no "Put pyAPRS behind nginx on ports 80/443 now (optional; TLS is offered next)?" "n"; then
    log "skipping nginx; run deploy/setup-nginx.sh --interactive any time later"
    return 0
  fi
  "$setup" --interactive
}

# ---------------------------------------------------------------------------
# Packages (shared by pyCluster, pyPBBS and pyAPRS: keep these in step).
# Installs only what is missing, so install.sh and upgrade.sh both use it.
# Set PYAPRS_PKG_AUTO_INSTALL=0 to manage packages yourself.
# ---------------------------------------------------------------------------
PYAPRS_WITH_RF="${PYAPRS_WITH_RF:-auto}"

package_installed() {
  case "$(pkg_manager)" in
    apt) dpkg-query -W -f='${Status}' "$1" 2>/dev/null | grep -q "install ok installed" ;;
    dnf|yum) rpm -q "$1" >/dev/null 2>&1 ;;
    *) return 1 ;;
  esac
}

install_packages() {
  [ "$PYAPRS_PKG_AUTO_INSTALL" = "1" ] || return 0
  [ "$#" -gt 0 ] || return 0
  local mgr pkg rc=0
  local -a missing=()
  mgr="$(pkg_manager)" || die "no supported package manager found"
  for pkg in "$@"; do
    package_installed "$pkg" || missing+=("$pkg")
  done
  [ "${#missing[@]}" -gt 0 ] || return 0
  log "installing packages: ${missing[*]}"
  case "$mgr" in
    apt)
      export DEBIAN_FRONTEND=noninteractive
      if [ -z "${PYAPRS_APT_UPDATED:-}" ]; then
        apt-get update -qq || warn "apt-get update failed; trying the existing package lists"
        PYAPRS_APT_UPDATED=1
      fi
      apt-get install -y -qq "${missing[@]}" || rc=$?
      ;;
    dnf)
      dnf install -y --setopt=install_weak_deps=False "${missing[@]}" || rc=$?
      ;;
    yum)
      yum install -y "${missing[@]}" || rc=$?
      ;;
  esac
  return "$rc"
}

install_optional_packages() {
  local pkg
  for pkg in "$@"; do
    install_packages "$pkg" || log "optional package not installed: $pkg"
  done
}

# The same baseline on every host of the suite.
ensure_base_packages() {
  case "$(pkg_manager)" in
    apt) install_packages rsync python3 ca-certificates curl git sudo tar gzip openssl iproute2 procps sqlite3 ;;
    dnf|yum) install_packages rsync python3 ca-certificates curl git sudo tar gzip openssl iproute procps-ng sqlite policycoreutils ;;
    *) die "no supported package manager found" ;;
  esac
}

# Radio hosts (a sound card present, or PYAPRS_WITH_RF=1): Dire Wolf, ALSA
# tools for levels, Hamlib's rigctl (SHARI PTT) and pyserial (SA818).
# Servers without audio (the ai3i.net VMs) skip this; PYAPRS_WITH_RF=0 forces it off.
radio_host() {
  case "$PYAPRS_WITH_RF" in
    1|yes|true) return 0 ;;
    0|no|false) return 1 ;;
  esac
  ls /proc/asound/card[0-9]* >/dev/null 2>&1
}

ensure_radio_packages() {
  radio_host || return 0
  case "$(pkg_manager)" in
    apt) install_optional_packages direwolf alsa-utils libhamlib-utils python3-serial ;;
    dnf|yum) install_optional_packages direwolf alsa-utils hamlib python3-pyserial ;;
  esac
}

# SA818 radio modules (SHARI boards): installs this release's sa818 tool as
# /usr/local/bin/sa818 and sa818.service (re-sends /etc/sa818.conf at boot),
# and lets pyAPRS's group edit /etc/sa818.conf so the SysOp console's SA818
# page can save settings without root. Radio hosts only; hosts without an
# /etc/sa818.conf get the tool but the boot unit stays off.
install_sa818_support() {
  radio_host || return 0
  local root src unit
  root="$(repo_root)"
  src="$root/src/pyaprs/sa818.py"
  unit="$root/deploy/systemd/sa818.service"
  [ -f "$src" ] || return 0
  if [ -f /usr/local/bin/sa818 ] && ! cmp -s "$src" /usr/local/bin/sa818 \
     && [ ! -e /usr/local/bin/sa818.bkp ] && ! grep -q "Shared by pyCluster, pyPBBS and pyAPRS" /usr/local/bin/sa818; then
    cp -p /usr/local/bin/sa818 /usr/local/bin/sa818.bkp
    log "kept the previous sa818 tool as /usr/local/bin/sa818.bkp"
  fi
  install -m 0755 -o root -g root "$src" /usr/local/bin/sa818
  if [ -f "$unit" ] && ! cmp -s "$unit" /etc/systemd/system/sa818.service; then
    install -m 0644 -o root -g root "$unit" /etc/systemd/system/sa818.service
    systemctl daemon-reload
  fi
  if [ -f /etc/sa818.conf ]; then
    chgrp "$PYAPRS_GROUP" /etc/sa818.conf 2>/dev/null || true
    chmod 0664 /etc/sa818.conf
    systemctl enable sa818.service >/dev/null 2>&1 || true
  fi
}

time_sync_provider() {
  local unit
  for unit in chronyd.service chrony.service systemd-timesyncd.service ntpd.service ntpsec.service openntpd.service; do
    if systemctl is-active "$unit" >/dev/null 2>&1; then
      printf '%s' "$unit"
      return 0
    fi
  done
  return 1
}

# Only installs chrony when nothing synchronizes the clock yet (on Debian
# chrony and systemd-timesyncd conflict; a working one is left alone).
ensure_time_sync_packages() {
  time_sync_provider >/dev/null 2>&1 && return 0
  install_packages chrony || warn "could not install chrony; configure a time source manually"
}

enable_time_sync_service() {
  local unit
  for unit in chronyd.service chrony.service systemd-timesyncd.service; do
    if systemctl list-unit-files "$unit" >/dev/null 2>&1; then
      systemctl enable --now "$unit" >/dev/null 2>&1 || true
      break
    fi
  done
  command -v timedatectl >/dev/null 2>&1 && timedatectl set-ntp true >/dev/null 2>&1 || true
  if unit="$(time_sync_provider)"; then
    log "time synchronization: $unit"
  else
    warn "no time synchronization service is running; packet timestamps, APRS-IS and linked nodes need an accurate clock"
  fi
}
