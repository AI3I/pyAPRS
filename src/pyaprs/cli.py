"""Command-line helpers for pyAPRS."""
from __future__ import annotations

import argparse
import asyncio
import logging
from pathlib import Path
import sys

from . import __version__
from .aprs import parse_ax25_ui
from .auth import generate_admin_password, hash_password
from .ax25.frame import AX25Frame
from .config import generate_admin_token, load_config


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pyaprs")
    parser.add_argument("--config", default="config/pyaprs.toml")
    parser.add_argument("--log-level", default="INFO")
    parser.add_argument("--version", action="version", version=f"pyAPRS {__version__}")
    sub = parser.add_subparsers(dest="command")

    decode = sub.add_parser("decode-ax25-hex", help="Decode a hex AX.25 UI packet as APRS")
    decode.add_argument("packet_hex", help="AX.25 frame bytes as hexadecimal text")
    sub.add_parser("serve-web", help="Run the pyAPRS web administration service")
    sub.add_parser("generate-admin-token", help="Generate a token for [web].admin_token")
    sub.add_parser("generate-admin-password", help="Generate an initial SYSOP password")
    hash_pw = sub.add_parser("hash-password", help="Hash an admin password for [web].admin_password_hash")
    hash_pw.add_argument("password", nargs="?", help="Password to hash; prompts if omitted")
    return parser


def _cmd_decode_ax25_hex(packet_hex: str) -> int:
    try:
        frame = AX25Frame.decode(bytes.fromhex(packet_hex))
    except ValueError as exc:
        print(f"decode error: {exc}", file=sys.stderr)
        return 2

    packet = parse_ax25_ui(frame)
    if packet is None:
        print("not an APRS UI frame")
        return 1

    print(f"source      : {packet.source}")
    print(f"destination : {packet.destination}")
    print(f"path        : {','.join(packet.path) if packet.path else '<none>'}")
    print(f"type        : {packet.category} ({packet.type_code})")
    if packet.addressee:
        print(f"addressee   : {packet.addressee}")
    if packet.text:
        print(f"text        : {packet.text}")
    print(f"info        : {packet.info}")
    return 0


async def _cmd_serve_web(config_path: str) -> None:
    import time

    from .igate import IGate
    from .runtime import APRSISReceiver, BeaconService, KissTCPReceiver
    from .telemetry import TelemetryService
    from .weather import WeatherService
    from .store import APRSHeardStore
    from .web.app import WebApp
    from .web_server import HTTPServer

    cfg = load_config(config_path)
    _apply_default_aprs_is_filter(cfg)
    config_file = Path(config_path)
    data_dir = config_file.parent.parent / "data" if config_file.parent.name == "config" else Path("data")
    heard = APRSHeardStore(db_path=data_dir / "activity.sqlite3", history_days=cfg.web.history_days)
    receiver = KissTCPReceiver(
        cfg.kiss,
        heard,
        digipeater=cfg.digipeater if cfg.safety.rf_transmit_enabled else None,
        node_call=cfg.node.call,
    )
    beacon = BeaconService(cfg.node, cfg.beacon, receiver.transmitter)
    igate = IGate(cfg.aprs_is, cfg.safety, cfg.node.call, receiver.transmitter)
    receiver.igate = igate
    aprs_is = APRSISReceiver(cfg.aprs_is, heard, login_call=cfg.node.call, igate=igate)
    weather = WeatherService(cfg, receiver.transmitter, igate)
    started = time.time()

    def telemetry_context() -> dict:
        rx, isrx = receiver.status(), aprs_is.status()
        stats = heard.activity_stats()
        ig = igate.status()
        return {
            "rf_packets_total": rx.get("packets_received"),
            "decode_errors_total": rx.get("decode_errors"),
            "is_packets_total": isrx.get("packets_received"),
            "igate_uploads_total": ig.get("uploaded"),
            "igate_gated_total": ig.get("gated_to_rf"),
            "rf_stations_1h": stats.get("rf_stations_1h"),
            "kiss": bool(rx.get("connected")),
            "aprs_is": bool(isrx.get("connected") and isrx.get("verified")),
            "digi": bool(cfg.digipeater.enabled and cfg.safety.rf_transmit_enabled
                         and (cfg.digipeater.wide1_1 or cfg.digipeater.widen_n)),
            "igate": bool(cfg.aprs_is.enabled and cfg.aprs_is.rf_to_is and ig.get("aprs_is_connected")),
            "weather_ok": None if not cfg.weather.enabled else (
                weather.observation is not None and not weather.last_error),
            "temperature_f": weather.observation.temperature_f if weather.observation else None,
            "started_at_epoch": started,
        }

    telemetry = TelemetryService(cfg, receiver.transmitter, igate, context=telemetry_context)
    receiver.start()
    aprs_is.start()
    weather.start()
    telemetry.start()
    if cfg.safety.rf_transmit_enabled:
        beacon.start()
    app = WebApp(
        cfg,
        heard=heard,
        receiver=receiver,
        aprs_is=aprs_is,
        beacon=beacon,
        weather=weather,
        telemetry=telemetry,
        config_path=config_path,
    )
    # Two listeners, as in pyCluster: the SysOp console and admin API, and
    # the public pages. nginx (deploy/setup-nginx.sh) puts both on 80/443.
    server = HTTPServer(
        cfg.web.host,
        cfg.web.port,
        app.handle_request,
        static_dir=app.static_dir,
        strip_prefix="/sysop",
        index_file="sysop.html",
    )
    await server.start()
    print(f"pyAPRS SysOp console listening on http://{cfg.web.host}:{cfg.web.port}/")
    if cfg.public_web.enabled:
        public_server = HTTPServer(
            cfg.public_web.host,
            cfg.public_web.port,
            app.handle_public_request,
            static_dir=app.static_dir,
        )
        await public_server.start()
        print(f"pyAPRS public pages listening on http://{cfg.public_web.host}:{cfg.public_web.port}/")
    try:
        await asyncio.Event().wait()
    finally:
        await receiver.stop()
        await aprs_is.stop()
        await beacon.stop()
        await weather.stop()
        await telemetry.stop()
        await server.stop()


def _apply_default_aprs_is_filter(cfg) -> None:
    if (
        cfg.aprs_is.enabled
        and cfg.aprs_is.port == 14580
        and not cfg.aprs_is.filter
        and cfg.node.latitude
        and cfg.node.longitude
    ):
        cfg.aprs_is.filter = f"r/{cfg.node.latitude:.5f}/{cfg.node.longitude:.5f}/100"


def main(argv: list[str] | None = None) -> None:
    parser = _build_parser()
    args = parser.parse_args(argv)
    logging.basicConfig(level=getattr(logging, args.log_level.upper(), logging.INFO))
    if args.command == "decode-ax25-hex":
        raise SystemExit(_cmd_decode_ax25_hex(args.packet_hex))
    if args.command == "serve-web":
        asyncio.run(_cmd_serve_web(args.config))
        return
    if args.command == "generate-admin-token":
        print(generate_admin_token())
        return
    if args.command == "generate-admin-password":
        print(generate_admin_password())
        return
    if args.command == "hash-password":
        password = args.password
        if password is None:
            import getpass
            password = getpass.getpass("Password: ")
        print(hash_password(password))
        return
    parser.print_help()


if __name__ == "__main__":
    main()
