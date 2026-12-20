"""Console upgrade routes and the deploy pieces behind them (pyCluster design)."""
from __future__ import annotations

import json
from pathlib import Path

from pyaprs.auth import hash_password
from pyaprs.config import AppConfig
from pyaprs.web import app as web_app
from pyaprs.web.app import WebApp
from pyaprs.web_server import HTTPRequest

ROOT = Path(__file__).resolve().parent.parent


def _request(path: str, *, method: str = "GET", body: bytes = b"", token: str = "") -> HTTPRequest:
    headers = {"authorization": f"Bearer {token}"} if token else {}
    return HTTPRequest(method=method, path=path, query="", headers=headers, body=body)


async def _signed_in(tmp_path: Path) -> tuple[WebApp, str]:
    (tmp_path / "config").mkdir()
    cfg_path = tmp_path / "config" / "pyaprs.toml"
    cfg_path.write_text("", encoding="utf-8")
    cfg = AppConfig()
    cfg.web.admin_user = "SYSOP"
    cfg.web.admin_password_hash = hash_password("secret-password")
    app = WebApp(cfg, config_path=cfg_path)
    login = await app.handle_request(_request(
        "/api/admin/login", method="POST",
        body=json.dumps({"username": "sysop", "password": "secret-password"}).encode(),
    ))
    return app, json.loads(login.body)["token"]


async def test_upgrade_routes_need_sign_in(tmp_path):
    app, _ = await _signed_in(tmp_path)
    for method, path in (("GET", "/api/admin/upgrade/status"), ("POST", "/api/admin/upgrade/request")):
        response = await app.handle_request(_request(path, method=method))
        assert response.status == 401


async def test_upgrade_status_reports_availability(tmp_path, monkeypatch):
    app, token = await _signed_in(tmp_path)
    monkeypatch.setattr(web_app, "detect_upgrade_availability",
                        lambda root, version: {"current_version": version, "available": True, "available_version": "1.0.1"})
    response = await app.handle_request(_request("/api/admin/upgrade/status", token=token))
    body = json.loads(response.body)
    assert response.status == 200
    assert body["status"] == {"state": "idle", "running": False}
    assert body["availability"]["available_version"] == "1.0.1"
    assert body["log_path"] == str(tmp_path / "logs" / "upgrade.log")


async def test_upgrade_request_is_queued_once(tmp_path):
    app, token = await _signed_in(tmp_path)
    response = await app.handle_request(_request("/api/admin/upgrade/request", method="POST", token=token))
    assert response.status == 200
    queued = json.loads((tmp_path / "data" / "upgrade-request.json").read_text(encoding="utf-8"))
    assert queued["requested_by"] == "SYSOP"
    (tmp_path / "data" / "upgrade-status.json").write_text('{"state": "running"}', encoding="utf-8")
    again = await app.handle_request(_request("/api/admin/upgrade/request", method="POST", token=token))
    assert again.status == 409


def test_upgrade_script_backs_up_checks_health_and_recovers():
    script = (ROOT / "deploy" / "upgrade.sh").read_text(encoding="utf-8")
    order = ["refresh_source_tags_best_effort", "arm_maintenance_failure_recovery", "stop_service",
             "backup_runtime_snapshot upgrade-preflight", "sync_tree", "install_or_refresh_upgrade_units",
             "restart_service_hard", "wait_for_runtime_ready", "write_deployment_state upgrade",
             "disarm_maintenance_failure_recovery"]
    positions = [script.index(step) for step in order]
    assert positions == sorted(positions)


def test_upgrade_units_stay_on_the_git_checkout():
    lib = (ROOT / "deploy" / "lib.sh").read_text(encoding="utf-8")
    assert 'PYAPRS_SOURCE_ROOT="${PYAPRS_SOURCE_ROOT:-/usr/src/pyAPRS}"' in lib
    assert 'src="$(upgrade_source_root)"' in lib
    assert "install_packages rsync python3 ca-certificates curl git" in lib
    path_unit = (ROOT / "deploy" / "systemd" / "pyaprs-upgrade.path").read_text(encoding="utf-8")
    assert "PathExists=/opt/pyAPRS/data/upgrade-request.json" in path_unit
