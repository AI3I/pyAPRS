#!/usr/bin/env bash
set -euo pipefail
SCRIPT_DIR="$(cd "$(dirname "$0")" && pwd)"
# shellcheck source=deploy/lib.sh
. "$SCRIPT_DIR/lib.sh"

require_root
ensure_base_packages
ensure_time_sync_packages
ensure_radio_packages
ensure_supported_python
refresh_source_tags_best_effort
log "upgrading pyAPRS in $PYAPRS_APP_DIR"
arm_maintenance_failure_recovery
stop_service
backup_runtime_snapshot upgrade-preflight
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
wait_for_systemd_active "$PYAPRS_SERVICE_NAME" 45 || die "service failed to restart"
wait_for_runtime_ready 45 || { report_runtime_failure; die "the web listener failed its health check"; }
write_deployment_state upgrade
disarm_maintenance_failure_recovery
log "upgrade complete"
