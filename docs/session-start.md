# pyReporter Session Start Notes

We are starting a new, independent project named `pyReporter` under
`~/GitHub/pyReporter`.

The intent is to build something adjacent to pyBulletin, but for APRS instead
of BBS operation. It should reuse practical packet-radio building blocks from
pyBulletin where they are cleanly separable, while keeping APRS-specific
features out of pyBulletin.

## Product Goal

Build an APRS/reporting suite with:

- receive-only APRS monitoring first
- web administration from the start
- token-protected admin access
- KISS TCP support first, especially through Dire Wolf
- later KISS serial, native AFSK reuse, APRS-IS, beaconing, objects/items,
  weather, telemetry, and igate/digipeat policy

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

The two projects can share concepts and some copied code, but should not become
the same service.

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
- token-generated web admin scaffold
- static admin dashboard shell
- APRS parser for plain-text AX.25 UI frames
- tests for AX.25/KISS/HDLC, APRS parsing, and web admin auth/status

Useful commands before the package is installed:

```bash
python3 -m pytest -q
PYTHONPATH=src python3 -m pyreporter.cli generate-admin-token
PYTHONPATH=src python3 -m pyreporter.cli --config config/pyreporter.toml serve-web
```

Not implemented yet:

- live KISS TCP listener
- serial KISS listener
- database/storage
- live web dashboard updates
- APRS-IS client
- digipeat/igate policy
- station/object/weather normalization
- native AFSK runtime reuse

## Recommended Next Development Order

1. Add a KISS TCP receive loop that connects to Dire Wolf and emits decoded
   AX.25 frames.
2. Feed UI frames into `pyreporter.aprs.parse_ax25_ui`.
3. Add an in-memory station/heard store.
4. Expose `/api/admin/stations` in the web admin.
5. Add a dashboard table/map-friendly JSON model.
6. Add persistent SQLite storage.
7. Add APRS-IS only after local RF receive is stable.
8. Add beaconing and igate/digipeat policy last, because policy mistakes can
   create RF or APRS-IS network problems.

## Hardware Direction

Use Dire Wolf KISS TCP first. That covers many interfaces without custom code:

- SHARI / SA818 boards
- Kits4Hams DINAH / PAUL
- Masters Communications RA/DRA
- DigiRig Mobile
- CM108/CM119/URI/RIM-style USB interfaces
- normal USB soundcards with VOX or external PTT

Native AFSK should be considered later after the APRS application shape is
stable.

## Important Tone For Future Work

Be honest about what is implemented versus scaffolded. Do not claim APRS-IS,
igate, digipeat, or live KISS receive is done until it is actually working and
tested.
