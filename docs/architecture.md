# Architecture Notes

pyReporter starts as a separate APRS/reporting codebase, not a pyBulletin
feature branch.

## Shared Building Blocks

Copied from pyBulletin:

- `pyreporter.ax25.frame`: AX.25 address and frame encode/decode
- `pyreporter.ax25.hdlc`: HDLC/FCS helpers for raw modem channels
- `pyreporter.transport.kiss`: KISS framing encode/decode

These are intentionally pure-codec modules with no BBS dependency.

## Separate Responsibilities

pyBulletin:

- connected-mode AX.25 BBS sessions
- Telnet and web/sysop services
- users, messages, files, forwarding

pyReporter:

- APRS UI-frame receive/parse
- APRS object/item/status/message/weather handling
- APRS-IS and igate policy
- optional beaconing and reporting

## First Runtime Target

Dire Wolf KISS TCP should be the first runtime input. It keeps hardware
support broad across SHARI, DINAH, Masters RA/DRA, DigiRig Mobile, CM108/CM119,
and normal soundcard interfaces while pyReporter grows APRS-specific behavior.
