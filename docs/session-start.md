# pyReporter Session Start Notes

We are starting a new, independent project named `pyReporter` under
`~/GitHub/pyReporter`.

The intent is to build something adjacent to pyBulletin, but for APRS instead
of BBS operation. It should reuse practical packet-radio building blocks from
pyBulletin where they are cleanly separable, while keeping APRS-specific
features out of pyBulletin.

## Product Goal

Build a full APRS node/reporting suite with:

- receive-only APRS monitoring first
- web administration from the start
- conventional `SYSOP` username/password admin access
- KISS TCP support first, especially through Dire Wolf
- micro-node deployment support for Raspberry Pi and Kits4Hams SHARI /
  SA818-style hardware
- APRS protocol fluency targeting APRS 1.0.1, 1.1, and practical 1.2 updates
- later KISS serial, native AFSK reuse from pyBulletin, APRS-IS, beaconing,
  objects/items, weather, telemetry, messaging, and igate/digipeat policy

## Relationship To pyBulletin

pyBulletin remains the BBS:

- connected-mode AX.25 sessions
- Telnet access
- users, messages, files
- B2F/FBB forwarding
- sysop console for BBS administration

pyReporter should become the APRS tool:

- APRS UI-frame parsing
- heard APRS stations
- status/message/object/item/weather/telemetry reports
- APRS-IS integration
- web dashboard and administration
- optional RF beaconing and igate/digipeat behavior
- full APRS node operation with small RF hardware

The two projects can share concepts and some copied code, but should not become
the same service.

Important RF design point: Dire Wolf KISS TCP is the first supported path, but
not the only intended path. Keep KISS TCP, KISS serial, and native AFSK as peer
transport backends feeding the same APRS runtime. pyBulletin's native AFSK,
HDLC, audio, PTT selector, and RF doctor/test patterns are intended future
source material for pyReporter once APRS application behavior is stable.

## Building Blocks Carried Over

Initial scaffold carries over these pyBulletin modules into the `pyreporter`
namespace:

- `pyreporter.ax25.frame`: AX.25 address/frame encode and decode
- `pyreporter.ax25.hdlc`: HDLC/FCS helpers
- `pyreporter.transport.kiss`: KISS framing codec
- `pyreporter.web_server`: pure-stdlib HTTP/WebSocket server

New pyReporter-specific modules:

- `pyreporter.aprs`: basic APRS parser for AX.25 UI frames
- `pyreporter.config`: small config model
- `pyreporter.web.app`: token-protected admin API and static UI
- `pyreporter.cli`: CLI entry point with `serve-web`, token generation, and
  AX.25 hex decode helper

## Current Scaffold Status

Implemented:

- Python package metadata
- basic README
- config file at `config/pyreporter.toml`
- `SYSOP` username/password web admin scaffold
- static admin dashboard shell
- APRS parser for plain-text AX.25 UI frames
- receive-only KISS TCP runtime for Dire Wolf-style TCP KISS ports
- in-memory heard-station and recent-packet store
- authenticated station and packet admin API endpoints
- tests for AX.25/KISS/HDLC, APRS parsing, and web admin auth/status

Useful commands before the package is installed:

```bash
python3 -m pytest -q
PYTHONPATH=src python3 -m pyreporter.cli generate-admin-token
PYTHONPATH=src python3 -m pyreporter.cli generate-admin-password
PYTHONPATH=src python3 -m pyreporter.cli hash-password
PYTHONPATH=src python3 -m pyreporter.cli --config config/pyreporter.toml serve-web
```

Not implemented yet:

- serial KISS listener
- database/storage
- APRS-IS client
- digipeat/igate policy
- station/object/weather normalization
- native AFSK runtime reuse

## Recommended Next Development Order

1. Exercise the KISS TCP receiver against a real Dire Wolf instance and sample
   local APRS traffic.
2. Add map-friendly position/object/weather normalization.
3. Add persistent SQLite storage.
4. Add KISS serial support.
5. Add APRS-IS only after local RF receive is stable.
6. Add beaconing and igate/digipeat policy last, because policy mistakes can
   create RF or APRS-IS network problems.

## Hardware Direction

Use Dire Wolf KISS TCP first. That covers many interfaces without custom code
and is the right first deployment path for micro-nodes such as Raspberry Pi +
Kits4Hams SHARI / SA818 boards:

- SHARI / SA818 boards
- Kits4Hams DINAH / PAUL
- Masters Communications RA/DRA
- DigiRig Mobile
- CM108/CM119/URI/RIM-style USB interfaces
- normal USB soundcards with VOX or external PTT

Native AFSK should be considered later after the APRS application shape is
stable. When that starts, use pyBulletin's Bell 202 audio, HDLC, logical RF
port, and PTT selector work as the reference instead of inventing a second RF
stack.

## Important Tone For Future Work

Be honest about what is implemented versus scaffolded. Do not claim APRS-IS,
igate, digipeat, or live KISS receive is done until it is actually working and
tested.
