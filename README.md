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
tracking, weather reports, messaging, and digipeat/igate policy without
dragging those concerns into the BBS service. The target is a full APRS node
that can run as a small RF micro-node, not only a passive dashboard.

Protocol work targets APRS Protocol Reference 1.0.1 plus the APRS 1.1 addendum
and practical APRS 1.2 updates. See
[`docs/aprs-protocol-target.md`](docs/aprs-protocol-target.md).

## Current Status

Implemented:

- AX.25 frame codec carried over from pyBulletin
- HDLC helper codec carried over from pyBulletin
- KISS frame codec carried over from pyBulletin
- Basic APRS parser for AX.25 UI frames
- Receive-only KISS TCP loop for Dire Wolf-style TNCs
- In-memory heard-station and recent-packet store
- Token-protected web administration scaffold
- CLI helpers for web service startup, token generation, and decoding
  hex-encoded AX.25 UI packets

Not yet implemented:

- KISS serial listener
- APRS-IS client
- digipeater/igate policy
- position/weather/object normalization
- native AFSK runtime integration

## Development

```bash
python3 -m pytest -q
PYTHONPATH=src python3 -m pyreporter.cli generate-admin-password
PYTHONPATH=src python3 -m pyreporter.cli hash-password
PYTHONPATH=src python3 -m pyreporter.cli --config config/pyreporter.toml serve-web
PYTHONPATH=src python3 -m pyreporter.cli decode-ax25-hex '<hex-packet>'
```

The web admin defaults to `http://127.0.0.1:8090/`. Set `[web].admin_user`
and `[web].admin_password_hash` in `config/pyreporter.toml` before using
authenticated admin APIs. Deploy installs generate a default `SYSOP` password.
Set `[kiss].transport = "tcp"` to connect to a local Dire Wolf KISS TCP port.

For a fresh development session, start with
[`docs/session-start.md`](docs/session-start.md).

## Deployment

Deployment helpers live in `deploy/`:

```bash
sudo ./deploy/install.sh
sudo ./deploy/upgrade.sh
sudo ./deploy/repair.sh
sudo KEEP_DATA=1 KEEP_CONFIG=1 ./deploy/uninstall.sh
sudo ./deploy/setup-nginx.sh --domain pyreporter.example.net --email you@example.net
sudo ./deploy/doctor.sh pyreporter.example.net
```

The default install path is `/opt/pyReporter`, with a `pyreporter.service`
systemd unit bound to `127.0.0.1:8090`. The installer generates initial `SYSOP`
credentials at `/root/pyreporter-initial-sysop.txt` if the deployed config has
no admin password hash.

## Practical Direction

The first useful target should be receive-only APRS over Dire Wolf KISS TCP.
That gives quick field value with the least risk:

1. Connect to Dire Wolf over TCP KISS.
2. Decode AX.25 UI frames.
3. Parse APRS source, destination, path, packet type, and message/status text.
4. Store/display recent stations.
5. Add APRS-IS and beaconing after local receive is stable.

RF backend direction:

- `kiss_tcp` for Dire Wolf/soundmodem and SHARI-style first deployments.
- `kiss_serial` for hardware KISS TNCs.
- `afsk` later, reusing pyBulletin's Bell 202 audio, HDLC, RF channel, and PTT
  selector work where practical.
