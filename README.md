# pyReporter

APRS reporting and packet-radio telemetry tools.

This project is intentionally separate from pyBulletin. The overlap is at the
radio plumbing layer, not the application layer:

- AX.25 frame encode/decode
- HDLC helpers for raw modem work
- KISS framing
- APRS UI-frame parsing

pyBulletin should remain focused on BBS sessions, users, messages, files, and
forwarding. pyReporter can grow APRS receive, beaconing, APRS-IS, object/item
tracking, weather reports, and digipeat/igate policy without dragging those
concerns into the BBS service.

## Current Status

Implemented:

- AX.25 frame codec carried over from pyBulletin
- HDLC helper codec carried over from pyBulletin
- KISS frame codec carried over from pyBulletin
- Basic APRS parser for AX.25 UI frames
- Token-protected web administration scaffold
- CLI helpers for web service startup, token generation, and decoding
  hex-encoded AX.25 UI packets

Not yet implemented:

- KISS TCP/serial listener
- APRS-IS client
- digipeater/igate policy
- position/weather/object normalization
- native AFSK runtime integration

## Development

```bash
python3 -m pytest -q
PYTHONPATH=src python3 -m pyreporter.cli generate-admin-token
PYTHONPATH=src python3 -m pyreporter.cli --config config/pyreporter.toml serve-web
PYTHONPATH=src python3 -m pyreporter.cli decode-ax25-hex '<hex-packet>'
```

The web admin defaults to `http://127.0.0.1:8090/`. Set `[web].admin_token`
in `config/pyreporter.toml` before using authenticated admin APIs.

For a fresh development session, start with
[`docs/session-start.md`](docs/session-start.md).

## Practical Direction

The first useful target should be receive-only APRS over Dire Wolf KISS TCP.
That gives quick field value with the least risk:

1. Connect to Dire Wolf over TCP KISS.
2. Decode AX.25 UI frames.
3. Parse APRS source, destination, path, packet type, and message/status text.
4. Store/display recent stations.
5. Add APRS-IS and beaconing after local receive is stable.
