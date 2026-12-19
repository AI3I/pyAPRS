from __future__ import annotations

import json

from pyaprs import __version__
from pyaprs.aprs import parse_info
from pyaprs.auth import hash_password, verify_password
from pyaprs.cli import _apply_default_aprs_is_filter
from pyaprs.config import AppConfig, load_config
from pyaprs.store import APRSHeardStore
from pyaprs.web.app import WebApp
from pyaprs.web_server import HTTPRequest
from pyaprs.weather import WeatherService


def _request(path: str, *, method: str = "GET", body: bytes = b"", token: str = "") -> HTTPRequest:
    headers = {}
    if token:
        headers["authorization"] = f"Bearer {token}"
    return HTTPRequest(method=method, path=path, query="", headers=headers, body=body)


async def test_health_endpoint():
    app = WebApp(AppConfig())

    response = await app.handle_request(_request("/api/health"))

    assert response is not None
    assert response.status == 200
    assert json.loads(response.body)["ok"] is True
    assert json.loads(response.body)["version"] == "1.0.0"
    assert __version__ == "1.0.0"


async def test_public_activity_endpoint():
    store = APRSHeardStore()
    packet = parse_info(source="AI3I-7", destination="APRS", info=">hello")
    message = parse_info(source="AI3I-8", destination="APRS", info=":SYSOP    :hello")
    assert packet is not None
    assert message is not None
    store.record(packet)
    store.record(message, channel="aprs-is")
    app = WebApp(AppConfig(), heard=store)

    response = await app.handle_request(_request("/api/activity"))

    assert response is not None
    assert response.status == 200
    body = json.loads(response.body)
    assert {packet["source"] for packet in body["packets"]} == {"AI3I-7", "AI3I-8"}
    assert body["aprs"]["heard"]["stations"] == 2
    assert body["aprs_is_messages"][0]["source"] == "AI3I-8"
    assert body["aprs_is_messages"][0]["addressee"] == "SYSOP"


async def test_public_station_detail_endpoint():
    store = APRSHeardStore()
    packet = parse_info(
        source="AI3I-7",
        destination="APRS",
        info="!4903.50N/07201.75W>hello",
    )
    assert packet is not None
    store.record(packet)
    app = WebApp(AppConfig(), heard=store)

    response = await app.handle_request(_request("/api/stations/AI3I-7"))

    assert response is not None
    assert response.status == 200
    body = json.loads(response.body)
    assert body["station"]["call"] == "AI3I-7"
    assert body["packets"][0]["comment"] == "hello"


async def test_public_messages_endpoint_separates_aprs_is_messages():
    store = APRSHeardStore()
    rf_message = parse_info(source="AI3I-7", destination="APRS", info=":SYSOP    :rf msg")
    is_message = parse_info(source="AI3I-8", destination="APRS", info=":SYSOP    :is msg")
    comment = parse_info(source="AI3I-9", destination="APRS", info="!4903.50N/07201.75W>not a message")
    assert rf_message is not None
    assert is_message is not None
    assert comment is not None
    store.record(rf_message, channel="rf")
    store.record(is_message, channel="aprs-is")
    store.record(comment, channel="aprs-is")
    app = WebApp(AppConfig(), heard=store)

    response = await app.handle_request(_request("/api/messages"))

    assert response is not None
    assert response.status == 200
    body = json.loads(response.body)
    assert [packet["source"] for packet in body["messages"]] == ["AI3I-8", "AI3I-7"]
    assert [packet["source"] for packet in body["aprs_is_messages"]] == ["AI3I-8"]
    assert body["aprs_is_messages"][0]["message_kind"] == "message"


async def test_sysop_route_serves_console():
    app = WebApp(AppConfig())

    response = await app.handle_request(_request("/sysop"))

    assert response is not None
    assert response.status == 200
    assert b"<title>pyAPRS System Operator</title>" in response.body
    assert b'<label for="callsign">Callsign</label>' in response.body
    assert b'value="SYSOP"' not in response.body
    assert response.body.index(b'id="cfg-node-latitude"') < response.body.index(b'id="cfg-node-longitude"')
    assert response.body.index(b'id="cfg-node-longitude"') < response.body.index(b'id="cfg-node-locator"')
    assert b'class="sidebar-nav"' in response.body
    assert b'href="#node"' in response.body
    assert b'class="panel" data-tab-panel="node"' in response.body
    assert b'<strong>Packet Tools</strong><span>Decode/Test</span>' in response.body
    assert b'pyAPRS System Operator Console</h1>' in response.body and b'At A Glance' in response.body
    assert b'id="stations-body"' not in response.body
    assert b"Configuration and Tools" in response.body
    assert b'data-tab-panel="node rf aprs-is digi beacon weather telemetry runtime">Save Configuration' in response.body
    assert b"Use decimal degrees, with south and west as negative" in response.body
    assert b'<label for="cfg-weather-source">Weather service</label><select id="cfg-weather-source">' in response.body
    assert b'<option value="disabled">None</option>' in response.body
    assert b'<option value="ambient">Ambient Weather</option>' in response.body
    assert b'id="tm-a5-offset"' in response.body and b'id="tm-b8-threshold"' in response.body
    assert b"Confirm Text" not in response.body
    assert b'<label for="cfg-aprs-is-radius">Download radius around the station (km)</label>' in response.body
    assert b"Gate internet messages to nearby RF stations" in response.body
    assert b'id="aprs-is-filter-status"' in response.body
    assert b"Runtime Diagnostics" in response.body
    assert b'class="panel diagnostics-panel" data-tab-panel="runtime"' in response.body
    assert b'id="diag-aprs-is-connected"' in response.body
    assert b'id="diag-kiss-last-frame"' in response.body
    assert b'id="diag-activity-packets"' in response.body
    assert b"Other Services" in response.body
    assert b'id="diag-weather-state"' in response.body
    assert b'id="diag-digi-policy"' in response.body


def test_public_page_has_feed_map_and_detail_column():
    static = WebApp(AppConfig()).static_dir
    body = (static / "index.html").read_bytes()

    # One live list on the left: search, filter chips, raw-packet switch.
    assert b'id="feed-list"' in body
    assert b'id="feed-search"' in body
    for name in (b"all", b"rf", b"weather", b"moving", b"objects", b"messages"):
        assert b'data-filter="' + name + b'"' in body
    assert b'id="feed-raw"' in body
    # Right column: map on top, then node overview / station detail in one place.
    assert body.index(b'id="feed-list"') < body.index(b'id="station-map"')
    assert body.index(b'id="station-map"') < body.index(b'id="overview"')
    assert body.index(b'id="overview"') < body.index(b'id="detail-body"')
    assert b'id="units-toggle"' in body
    # Standard APRS symbol sprites ship with the page, with their licensing file.
    for sheet in ("0", "1", "2"):
        assert (static / "aprs-symbols" / f"aprs-symbols-24-{sheet}.png").exists()
        assert (static / "aprs-symbols" / f"aprs-symbols-48-{sheet}.png").exists()
    assert (static / "aprs-symbols" / "COPYRIGHT.md").exists()
    assert b"hessu/aprs-symbols" in body

async def test_admin_status_requires_token():
    cfg = AppConfig()
    cfg.web.admin_token = "secret"
    app = WebApp(cfg)

    response = await app.handle_request(_request("/api/admin/status"))

    assert response is not None
    assert response.status == 401


async def test_public_aprs_is_passcode_endpoint_does_not_require_login():
    app = WebApp(AppConfig())

    response = await app.handle_request(HTTPRequest(
        method="GET",
        path="/api/aprs-is/passcode",
        query="call=AI3I-10",
        headers={},
        body=b"",
    ))

    assert response is not None
    assert response.status == 200
    body = json.loads(response.body)
    assert body["call"] == "AI3I-10"
    assert isinstance(body["passcode"], int)


async def test_admin_status_with_token():
    cfg = AppConfig()
    cfg.web.admin_token = "secret"
    cfg.node.call = "AI3I-10"
    cfg.weather.enabled = True
    cfg.weather.source = "ambient"
    cfg.digipeater.enabled = True
    app = WebApp(cfg)

    response = await app.handle_request(_request("/api/admin/status", token="secret"))

    assert response is not None
    assert response.status == 200
    body = json.loads(response.body)
    assert body["node"]["call"] == "AI3I-10"
    assert body["subsystems"]["weather"]["runtime"] == "not running"
    assert body["subsystems"]["weather"]["provider"] == "Ambient Weather"
    assert body["subsystems"]["digipeater"]["rf_transmit_blocked"] is True


def test_filtered_aprs_is_port_gets_default_radius_filter():
    cfg = AppConfig()
    cfg.node.latitude = 40.77083
    cfg.node.longitude = -79.54166
    cfg.aprs_is.enabled = True
    cfg.aprs_is.port = 14580
    cfg.aprs_is.filter = ""

    _apply_default_aprs_is_filter(cfg)

    assert cfg.aprs_is.filter == "r/40.77083/-79.54166/100"


async def test_admin_login_with_username_password():
    cfg = AppConfig()
    cfg.web.admin_user = "SYSOP"
    cfg.web.admin_password_hash = hash_password("secret-password")
    app = WebApp(cfg)

    login = await app.handle_request(_request(
        "/api/admin/login",
        method="POST",
        body=json.dumps({"username": "sysop", "password": "secret-password"}).encode(),
    ))

    assert login is not None
    assert login.status == 200
    token = json.loads(login.body)["token"]

    response = await app.handle_request(_request("/api/admin/status", token=token))

    assert response is not None
    assert response.status == 200


async def test_admin_login_accepts_callsign_field():
    cfg = AppConfig()
    cfg.web.admin_user = "SYSOP"
    cfg.web.admin_password_hash = hash_password("secret-password")
    app = WebApp(cfg)

    response = await app.handle_request(_request(
        "/api/admin/login",
        method="POST",
        body=json.dumps({"call": "sysop", "password": "secret-password"}).encode(),
    ))

    assert response is not None
    assert response.status == 200
    assert json.loads(response.body)["username"] == "SYSOP"


async def test_admin_login_rejects_bad_password():
    cfg = AppConfig()
    cfg.web.admin_password_hash = hash_password("secret-password")
    app = WebApp(cfg)

    response = await app.handle_request(_request(
        "/api/admin/login",
        method="POST",
        body=json.dumps({"username": "SYSOP", "password": "wrong"}).encode(),
    ))

    assert response is not None
    assert response.status == 401


async def test_admin_login_rejects_malformed_callsign():
    cfg = AppConfig()
    cfg.web.admin_password_hash = hash_password("secret-password")
    app = WebApp(cfg)

    response = await app.handle_request(_request(
        "/api/admin/login",
        method="POST",
        body=json.dumps({"call": "bad call", "password": "secret-password"}).encode(),
    ))

    assert response is not None
    assert response.status == 401


async def test_admin_stations_with_session():
    cfg = AppConfig()
    cfg.web.admin_password_hash = hash_password("secret-password")
    store = APRSHeardStore()
    packet = parse_info(source="AI3I-7", destination="APRS", info=">hello")
    assert packet is not None
    store.record(packet)
    app = WebApp(cfg, heard=store)
    login = await app.handle_request(_request(
        "/api/admin/login",
        method="POST",
        body=json.dumps({"username": "SYSOP", "password": "secret-password"}).encode(),
    ))
    assert login is not None
    token = json.loads(login.body)["token"]

    response = await app.handle_request(_request("/api/admin/stations", token=token))

    assert response is not None
    assert response.status == 200
    body = json.loads(response.body)
    assert body["stations"][0]["call"] == "AI3I-7"


async def test_admin_change_password_persists_config(tmp_path):
    config_path = tmp_path / "pyaprs.toml"
    config_path.write_text(
        "\n".join([
            "[web]",
            'host = "127.0.0.1"',
            "port = 8090",
            'admin_user = "SYSOP"',
            f'admin_password_hash = "{hash_password("old-password")}"',
            "",
        ])
    )
    cfg = load_config(config_path)
    app = WebApp(cfg, config_path=config_path)
    login = await app.handle_request(_request(
        "/api/admin/login",
        method="POST",
        body=json.dumps({"username": "SYSOP", "password": "old-password"}).encode(),
    ))
    assert login is not None
    token = json.loads(login.body)["token"]

    response = await app.handle_request(_request(
        "/api/admin/password",
        method="POST",
        token=token,
        body=json.dumps({
            "current_password": "old-password",
            "new_password": "new-password",
        }).encode(),
    ))

    assert response is not None
    assert response.status == 200
    updated = load_config(config_path)
    assert verify_password("new-password", updated.web.admin_password_hash)


async def test_admin_config_endpoint_persists_aprs_sections(tmp_path):
    config_path = tmp_path / "pyaprs.toml"
    config_path.write_text(
        "\n".join([
            "[web]",
            'admin_user = "SYSOP"',
            f'admin_password_hash = "{hash_password("secret-password")}"',
            "",
        ])
    )
    cfg = load_config(config_path)
    app = WebApp(cfg, config_path=config_path)
    login = await app.handle_request(_request(
        "/api/admin/login",
        method="POST",
        body=json.dumps({"username": "SYSOP", "password": "secret-password"}).encode(),
    ))
    assert login is not None
    token = json.loads(login.body)["token"]

    response = await app.handle_request(_request(
        "/api/admin/config",
        method="POST",
        token=token,
        body=json.dumps({
            "config": {
                "aprs_is": {
                    "enabled": True,
                    "server": "noam.aprs2.net",
                    "port": 14580,
                    "rf_to_is": True,
                },
                "node": {
                    "call": "AI3I-10",
                    "name": "AI3I APRS Node",
                    "locator": "EM00",
                    "latitude": 40.0,
                    "longitude": -75.0,
                },
                "digipeater": {
                    "enabled": True,
                    "wide1_1": True,
                    "max_hops": 1,
                },
                "beacon": {
                    "enabled": True,
                    "interval_seconds": 900,
                    "text": ">test beacon",
                },
                "safety": {
                    "rf_transmit_enabled": False,
                    "transmit_confirm_text": "TRANSMIT",
                },
            }
        }).encode(),
    ))

    assert response is not None
    assert response.status == 200
    updated = load_config(config_path)
    assert updated.node.call == "AI3I-10"
    assert updated.node.name == "AI3I APRS Node"
    assert updated.node.locator == "EM00"
    assert updated.node.latitude == 40.0
    assert updated.node.longitude == -75.0
    assert updated.aprs_is.enabled is True
    assert updated.aprs_is.server == "noam.aprs2.net"
    assert updated.aprs_is.rf_to_is is True
    assert updated.digipeater.wide1_1 is True
    assert updated.digipeater.max_hops == 1
    assert updated.beacon.interval_seconds == 900
    assert updated.safety.rf_transmit_enabled is False
    assert updated.safety.transmit_confirm_text == "TRANSMIT"


async def test_admin_config_endpoint_rejects_invalid_node_callsign(tmp_path):
    config_path = tmp_path / "pyaprs.toml"
    config_path.write_text(
        "\n".join([
            "[web]",
            'admin_user = "SYSOP"',
            f'admin_password_hash = "{hash_password("secret-password")}"',
            "",
        ])
    )
    cfg = load_config(config_path)
    app = WebApp(cfg, config_path=config_path)
    login = await app.handle_request(_request(
        "/api/admin/login",
        method="POST",
        body=json.dumps({"username": "SYSOP", "password": "secret-password"}).encode(),
    ))
    assert login is not None
    token = json.loads(login.body)["token"]

    response = await app.handle_request(_request(
        "/api/admin/config",
        method="POST",
        token=token,
        body=json.dumps({"config": {"node": {"call": "bad call"}}}).encode(),
    ))

    assert response is not None
    assert response.status == 400


async def test_admin_can_add_and_delete_additional_users(tmp_path):
    config_path = tmp_path / "pyaprs.toml"
    config_path.write_text(
        "\n".join([
            "[web]",
            'admin_user = "SYSOP"',
            f'admin_password_hash = "{hash_password("sysop-password")}"',
            "",
            "[users]",
            f'"SYSOP" = "{hash_password("sysop-password")}"',
            "",
        ])
    )
    cfg = load_config(config_path)
    app = WebApp(cfg, config_path=config_path)
    login = await app.handle_request(_request(
        "/api/admin/login",
        method="POST",
        body=json.dumps({"username": "SYSOP", "password": "sysop-password"}).encode(),
    ))
    assert login is not None
    token = json.loads(login.body)["token"]

    created = await app.handle_request(_request(
        "/api/admin/users",
        method="POST",
        token=token,
        body=json.dumps({"username": "AI3I", "password": "ai3i-password"}).encode(),
    ))

    assert created is not None
    assert created.status == 200
    assert {"username": "AI3I"} in json.loads(created.body)["users"]

    ai3i_login = await app.handle_request(_request(
        "/api/admin/login",
        method="POST",
        body=json.dumps({"username": "AI3I", "password": "ai3i-password"}).encode(),
    ))
    assert ai3i_login is not None
    assert ai3i_login.status == 200

    deleted = await app.handle_request(_request(
        "/api/admin/users/AI3I",
        method="DELETE",
        token=token,
    ))

    assert deleted is not None
    assert deleted.status == 200
    updated = load_config(config_path)
    assert "SYSOP" in updated.users
    assert "AI3I" not in updated.users

    listed = await app.handle_request(_request("/api/admin/users", token=token))
    assert json.loads(listed.body)["current_user"] == "SYSOP"
    self_delete = await app.handle_request(_request(
        "/api/admin/users/SYSOP",
        method="DELETE",
        token=token,
    ))
    assert self_delete.status == 400


async def test_admin_aprs_is_passcode_endpoint():
    cfg = AppConfig()
    cfg.web.admin_password_hash = hash_password("secret-password")
    app = WebApp(cfg)
    login = await app.handle_request(_request(
        "/api/admin/login",
        method="POST",
        body=json.dumps({"username": "SYSOP", "password": "secret-password"}).encode(),
    ))
    assert login is not None
    token = json.loads(login.body)["token"]

    response = await app.handle_request(HTTPRequest(
        method="GET",
        path="/api/admin/aprs-is/passcode",
        query="call=AI3I-10",
        headers={"authorization": f"Bearer {token}"},
        body=b"",
    ))

    assert response is not None
    assert response.status == 200
    body = json.loads(response.body)
    assert body["call"] == "AI3I-10"
    assert isinstance(body["passcode"], int)


async def test_admin_aprs_is_filter_endpoint_requires_node_position():
    cfg = AppConfig()
    cfg.web.admin_password_hash = hash_password("secret-password")
    cfg.node.latitude = 40.0
    cfg.node.longitude = -75.0
    app = WebApp(cfg)
    login = await app.handle_request(_request(
        "/api/admin/login",
        method="POST",
        body=json.dumps({"username": "SYSOP", "password": "secret-password"}).encode(),
    ))
    assert login is not None
    token = json.loads(login.body)["token"]

    response = await app.handle_request(HTTPRequest(
        method="GET",
        path="/api/admin/aprs-is/filter",
        query="radius=50",
        headers={"authorization": f"Bearer {token}"},
        body=b"",
    ))

    assert response is not None
    assert response.status == 200
    assert json.loads(response.body)["filter"] == "r/40.00000/-75.00000/50"


async def test_admin_grid_helper_endpoints():
    cfg = AppConfig()
    cfg.web.admin_password_hash = hash_password("secret-password")
    app = WebApp(cfg)
    login = await app.handle_request(_request(
        "/api/admin/login",
        method="POST",
        body=json.dumps({"username": "SYSOP", "password": "secret-password"}).encode(),
    ))
    assert login is not None
    token = json.loads(login.body)["token"]

    grid = await app.handle_request(HTTPRequest(
        method="GET",
        path="/api/admin/grid/from-latlon",
        query="lat=40&lon=-75",
        headers={"authorization": f"Bearer {token}"},
        body=b"",
    ))
    center = await app.handle_request(HTTPRequest(
        method="GET",
        path="/api/admin/grid/to-latlon",
        query="grid=FN20ma",
        headers={"authorization": f"Bearer {token}"},
        body=b"",
    ))

    assert grid is not None
    assert grid.status == 200
    assert json.loads(grid.body)["grid"] == "FN20ma"
    assert center is not None
    assert center.status == 200
    assert json.loads(center.body)["latitude"] == 40.020833


async def test_admin_aprs_is_receive_only_wizard_persists_safe_config(tmp_path):
    config_path = tmp_path / "pyaprs.toml"
    config_path.write_text(
        "\n".join([
            "[node]",
            'call = "AI3I-10"',
            "latitude = 40.0",
            "longitude = -75.0",
            "",
            "[web]",
            'admin_user = "SYSOP"',
            f'admin_password_hash = "{hash_password("secret-password")}"',
            "",
        ])
    )
    cfg = load_config(config_path)
    app = WebApp(cfg, config_path=config_path)
    login = await app.handle_request(_request(
        "/api/admin/login",
        method="POST",
        body=json.dumps({"username": "SYSOP", "password": "secret-password"}).encode(),
    ))
    assert login is not None
    token = json.loads(login.body)["token"]

    response = await app.handle_request(_request(
        "/api/admin/aprs-is/receive-only",
        method="POST",
        token=token,
        body=json.dumps({
            "call": "AI3I-10",
            "server": "rotate.aprs2.net",
            "port": 14580,
            "radius": 50,
        }).encode(),
    ))

    assert response is not None
    assert response.status == 200
    updated = load_config(config_path)
    assert updated.aprs_is.enabled is True
    assert updated.aprs_is.filter == "r/40.00000/-75.00000/50"
    assert updated.aprs_is.rf_to_is is True, "upload-only igate uploads"
    assert updated.aprs_is.is_to_rf_messages is False
    assert updated.safety.rf_transmit_enabled is False, "transmit setting left as it was (off)"


async def test_restart_endpoint_disabled_by_default():
    cfg = AppConfig()
    cfg.web.admin_password_hash = hash_password("secret-password")
    app = WebApp(cfg)
    login = await app.handle_request(_request(
        "/api/admin/login",
        method="POST",
        body=json.dumps({"username": "SYSOP", "password": "secret-password"}).encode(),
    ))
    assert login is not None
    token = json.loads(login.body)["token"]

    response = await app.handle_request(_request(
        "/api/admin/restart",
        method="POST",
        token=token,
    ))

    assert response is not None
    assert response.status == 503


async def test_admin_kiss_test_endpoint_uses_submitted_config(monkeypatch):
    cfg = AppConfig()
    cfg.web.admin_password_hash = hash_password("secret-password")
    app = WebApp(cfg)

    async def fake_test(kiss_cfg):
        return {
            "ok": True,
            "host": kiss_cfg.tcp_host,
            "port": kiss_cfg.tcp_port,
            "transport": kiss_cfg.transport,
        }

    monkeypatch.setattr("pyaprs.web.app.test_kiss_tcp_connection", fake_test)
    login = await app.handle_request(_request(
        "/api/admin/login",
        method="POST",
        body=json.dumps({"username": "SYSOP", "password": "secret-password"}).encode(),
    ))
    assert login is not None
    token = json.loads(login.body)["token"]

    response = await app.handle_request(_request(
        "/api/admin/kiss/test",
        method="POST",
        token=token,
        body=json.dumps({
            "kiss": {
                "transport": "tcp",
                "tcp_host": "127.0.0.2",
                "tcp_port": 9001,
                "default_port": 1,
            }
        }).encode(),
    ))

    assert response is not None
    assert response.status == 200
    body = json.loads(response.body)
    assert body["host"] == "127.0.0.2"
    assert body["port"] == 9001


async def test_admin_beacon_preview_endpoint():
    cfg = AppConfig()
    cfg.web.admin_password_hash = hash_password("secret-password")
    cfg.node.call = "AI3I-7"
    cfg.node.latitude = 40.0
    cfg.node.longitude = -75.0
    cfg.beacon.text = ">node"
    app = WebApp(cfg)
    login = await app.handle_request(_request(
        "/api/admin/login",
        method="POST",
        body=json.dumps({"username": "SYSOP", "password": "secret-password"}).encode(),
    ))
    assert login is not None
    token = json.loads(login.body)["token"]

    response = await app.handle_request(_request("/api/admin/beacon/preview", token=token))

    assert response is not None
    assert response.status == 200
    assert json.loads(response.body)["info"] == "!4000.00NI07500.00W&node"


async def test_admin_beacon_send_requires_rf_safety_interlock():
    cfg = AppConfig()
    cfg.web.admin_password_hash = hash_password("secret-password")
    app = WebApp(cfg, beacon=object())
    login = await app.handle_request(_request(
        "/api/admin/login",
        method="POST",
        body=json.dumps({"username": "SYSOP", "password": "secret-password"}).encode(),
    ))
    assert login is not None
    token = json.loads(login.body)["token"]

    response = await app.handle_request(_request(
        "/api/admin/beacon/send",
        method="POST",
        token=token,
        body=b"{}",
    ))

    assert response is not None
    assert response.status == 403
    assert "RF transmit is turned off" in json.loads(response.body)["error"]


async def test_admin_beacon_send_needs_only_rf_transmit_enabled():
    class FakeBeacon:
        async def send_once(self):
            return {"ok": True, "info": ">sent"}

    cfg = AppConfig()
    cfg.web.admin_password_hash = hash_password("secret-password")
    cfg.safety.rf_transmit_enabled = True
    app = WebApp(cfg, beacon=FakeBeacon())
    login = await app.handle_request(_request(
        "/api/admin/login",
        method="POST",
        body=json.dumps({"username": "SYSOP", "password": "secret-password"}).encode(),
    ))
    assert login is not None
    token = json.loads(login.body)["token"]

    cfg.safety.rf_transmit_enabled = False
    denied = await app.handle_request(_request(
        "/api/admin/beacon/send",
        method="POST",
        token=token,
        body=b"{}",
    ))
    cfg.safety.rf_transmit_enabled = True
    allowed = await app.handle_request(_request(
        "/api/admin/beacon/send",
        method="POST",
        token=token,
        body=b"{}",
    ))

    assert denied is not None
    assert denied.status == 403
    assert allowed is not None
    assert allowed.status == 200
    assert json.loads(allowed.body)["info"] == ">sent"


async def test_admin_weather_test_preview_and_rf_send():
    class FakeTx:
        def __init__(self):
            self.packets = []

        async def send(self, packet):
            self.packets.append(packet)
            return {"ok": True}

    cfg = AppConfig()
    cfg.web.admin_password_hash = hash_password("secret-password")
    cfg.node.call = "AI3I-7"
    cfg.node.latitude, cfg.node.longitude = 40.0, -75.0
    tx = FakeTx()
    app = WebApp(cfg, weather=WeatherService(cfg, tx))
    login = await app.handle_request(_request(
        "/api/admin/login", method="POST",
        body=json.dumps({"username": "SYSOP", "password": "secret-password"}).encode(),
    ))
    token = json.loads(login.body)["token"]
    preview = await app.handle_request(_request(
        "/api/admin/weather/test/preview", method="POST", token=token,
        body=b'{"case":"complete"}',
    ))
    assert preview.status == 200
    assert json.loads(preview.body)["packet"]["info"].endswith("h65b10185 pyAPRS WX test")
    assert not tx.packets
    denied = await app.handle_request(_request(
        "/api/admin/weather/test/send", method="POST", token=token,
        body=b'{"case":"complete"}',
    ))
    assert denied.status == 403 and not tx.packets
    cfg.safety.rf_transmit_enabled = True
    sent = await app.handle_request(_request(
        "/api/admin/weather/test/send", method="POST", token=token,
        body=b'{"case":"complete"}',
    ))
    assert sent.status == 200 and len(tx.packets) == 1


async def test_admin_packet_injection_records_sample_without_rf():
    cfg = AppConfig()
    cfg.web.admin_password_hash = hash_password("secret-password")
    store = APRSHeardStore()
    app = WebApp(cfg, heard=store)
    login = await app.handle_request(_request(
        "/api/admin/login",
        method="POST",
        body=json.dumps({"username": "SYSOP", "password": "secret-password"}).encode(),
    ))
    assert login is not None
    token = json.loads(login.body)["token"]

    response = await app.handle_request(_request(
        "/api/admin/inject",
        method="POST",
        token=token,
        body=json.dumps({"sample": "weather"}).encode(),
    ))

    assert response is not None
    assert response.status == 200
    body = json.loads(response.body)
    assert body["packet"]["source"] == "WXTEST"
    assert body["packet"]["channel"] == "injected"
    assert store.summary() == {"stations": 1, "packets": 1}


async def test_admin_packet_injection_records_raw_line_without_rf():
    cfg = AppConfig()
    cfg.web.admin_password_hash = hash_password("secret-password")
    store = APRSHeardStore()
    app = WebApp(cfg, heard=store)
    login = await app.handle_request(_request(
        "/api/admin/login",
        method="POST",
        body=json.dumps({"username": "SYSOP", "password": "secret-password"}).encode(),
    ))
    assert login is not None
    token = json.loads(login.body)["token"]

    response = await app.handle_request(_request(
        "/api/admin/inject",
        method="POST",
        token=token,
        body=json.dumps({"line": "TST>APRS:>raw injected"}).encode(),
    ))

    assert response is not None
    assert response.status == 200
    assert json.loads(response.body)["packet"]["text"] == "raw injected"


async def test_admin_packet_inspector_decodes_without_recording():
    cfg = AppConfig()
    cfg.web.admin_password_hash = hash_password("secret-password")
    store = APRSHeardStore()
    app = WebApp(cfg, heard=store)
    login = await app.handle_request(_request(
        "/api/admin/login",
        method="POST",
        body=json.dumps({"username": "SYSOP", "password": "secret-password"}).encode(),
    ))
    assert login is not None
    token = json.loads(login.body)["token"]

    response = await app.handle_request(_request(
        "/api/admin/inspect",
        method="POST",
        token=token,
        body=json.dumps({"sample": "weather"}).encode(),
    ))

    assert response is not None
    assert response.status == 200
    body = json.loads(response.body)
    assert body["packet"]["weather"]["temperature_f"] == 68
    assert store.summary() == {"stations": 0, "packets": 0}


async def test_admin_policy_simulator_reports_digipeat_decision_without_recording():
    cfg = AppConfig()
    cfg.web.admin_password_hash = hash_password("secret-password")
    cfg.node.call = "AI3I-10"
    cfg.digipeater.enabled = True
    cfg.digipeater.wide1_1 = True
    store = APRSHeardStore()
    app = WebApp(cfg, heard=store)
    login = await app.handle_request(_request(
        "/api/admin/login",
        method="POST",
        body=json.dumps({"username": "SYSOP", "password": "secret-password"}).encode(),
    ))
    assert login is not None
    token = json.loads(login.body)["token"]

    response = await app.handle_request(_request(
        "/api/admin/policy/simulate",
        method="POST",
        token=token,
        body=json.dumps({
            "line": "TEST-7>APRS,WIDE1-1:!4000.00N/07500.00W>sim"
        }).encode(),
    ))

    assert response is not None
    assert response.status == 200
    body = json.loads(response.body)
    assert body["digipeater"]["allow"] is True
    assert body["digipeater"]["path"] == ["AI3I-10*", "WIDE1*"]
    assert body["digipeater"]["rf_transmit_blocked"] is True
    assert store.summary() == {"stations": 0, "packets": 0}


async def test_admin_micro_node_profile_persists_safe_defaults(tmp_path):
    config_path = tmp_path / "pyaprs.toml"
    config_path.write_text(
        "\n".join([
            "[web]",
            'admin_user = "SYSOP"',
            f'admin_password_hash = "{hash_password("secret-password")}"',
            "",
        ])
    )
    cfg = load_config(config_path)
    app = WebApp(cfg, config_path=config_path)
    login = await app.handle_request(_request(
        "/api/admin/login",
        method="POST",
        body=json.dumps({"username": "SYSOP", "password": "secret-password"}).encode(),
    ))
    assert login is not None
    token = json.loads(login.body)["token"]

    response = await app.handle_request(_request(
        "/api/admin/profile/micro-node",
        method="POST",
        token=token,
    ))

    assert response is not None
    assert response.status == 200
    updated = load_config(config_path)
    assert updated.profile.name == "micro-node"
    assert updated.kiss.transport == "tcp"
    assert updated.beacon.enabled is False
    assert updated.digipeater.enabled is False
    assert updated.aprs_is.is_to_rf_messages is False
    assert updated.safety.rf_transmit_enabled is False
