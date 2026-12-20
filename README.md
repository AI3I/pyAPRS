# pyAPRS

APRS reporting and packet-radio telemetry tools.

This project is intentionally separate from pyPBBS. The overlap is at the
radio plumbing layer, not the application layer:

- AX.25 frame encode/decode
- HDLC helpers for raw modem work
- KISS framing
- APRS UI-frame parsing

pyPBBS should remain focused on BBS sessions, users, messages, files, and
forwarding. pyAPRS can grow APRS receive, beaconing, APRS-IS, object/item
tracking, weather reports, messaging, and digipeat/igate policy without
dragging those concerns into the BBS service. The target is a full APRS node
that can run as a small RF micro-node, not only a passive dashboard.

Protocol work targets APRS Protocol Reference 1.0.1 plus the APRS 1.1 addendum
and practical APRS 1.2 updates. See
[`docs/aprs-protocol-target.md`](docs/aprs-protocol-target.md).

## Current Status

Implemented:

- AX.25 frame codec carried over from pyPBBS
- HDLC helper codec carried over from pyPBBS
- KISS frame codec carried over from pyPBBS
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
PYTHONPATH=src python3 -m pyaprs.cli generate-admin-password
PYTHONPATH=src python3 -m pyaprs.cli hash-password
PYTHONPATH=src python3 -m pyaprs.cli --config config/pyaprs.toml serve-web
PYTHONPATH=src python3 -m pyaprs.cli decode-ax25-hex '<hex-packet>'
```

The SysOp console listens on `http://127.0.0.1:8080/` (`[web]`) and the public
pages on `http://127.0.0.1:8081/` (`[public_web]`), the same ports as pyCluster
and pyPBBS; see [`docs/web-and-nginx.md`](docs/web-and-nginx.md). Set `[web].admin_user`
and `[web].admin_password_hash` in `config/pyaprs.toml` before using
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
sudo ./deploy/setup-nginx.sh --interactive   # optional: nginx on 80/443, /sysop/, TLS
sudo ./deploy/doctor.sh pyaprs.example.net
```

The default install path is `/opt/pyAPRS`, with a `pyaprs.service` systemd
unit running the SysOp console on `127.0.0.1:8080` and the public pages on
`127.0.0.1:8081`. The installer generates initial `SYSOP` credentials at
`/root/pyaprs-initial-sysop.txt` if the deployed config has no admin password
hash.

Guides:

- [`docs/installation.md`](docs/installation.md): requirements, packages
  (including Dire Wolf on radio hosts), ports, install steps
- [`docs/upgrades.md`](docs/upgrades.md): console and shell upgrades,
  releases, backups and restore
- [`docs/web-and-nginx.md`](docs/web-and-nginx.md): the two web listeners,
  direct LAN access, `setup-nginx.sh` and TLS
- [`docs/sa818.md`](docs/sa818.md): programming the SA818 radio module on
  Kits4Hams SHARI micro nodes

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
- `afsk` later, reusing pyPBBS's Bell 202 audio, HDLC, RF channel, and PTT
  selector work where practical.
