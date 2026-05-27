"""Command-line helpers for pyReporter."""
from __future__ import annotations

import argparse
import asyncio
import logging
import sys

from . import __version__
from .aprs import parse_ax25_ui
from .ax25.frame import AX25Frame
from .config import generate_admin_token, load_config


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="pyreporter")
    parser.add_argument("--config", default="config/pyreporter.toml")
    parser.add_argument("--log-level", default="INFO")
    parser.add_argument("--version", action="version", version=f"pyReporter {__version__}")
    sub = parser.add_subparsers(dest="command")

    decode = sub.add_parser("decode-ax25-hex", help="Decode a hex AX.25 UI packet as APRS")
    decode.add_argument("packet_hex", help="AX.25 frame bytes as hexadecimal text")
    sub.add_parser("serve-web", help="Run the pyReporter web administration service")
    sub.add_parser("generate-admin-token", help="Generate a token for [web].admin_token")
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
    from .web.app import WebApp
    from .web_server import HTTPServer

    cfg = load_config(config_path)
    app = WebApp(cfg)
    server = HTTPServer(
        cfg.web.host,
        cfg.web.port,
        app.handle_request,
        static_dir=app.static_dir,
    )
    await server.start()
    print(f"pyReporter web admin listening on http://{cfg.web.host}:{cfg.web.port}/")
    try:
        await asyncio.Event().wait()
    finally:
        await server.stop()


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
    parser.print_help()


if __name__ == "__main__":
    main()
