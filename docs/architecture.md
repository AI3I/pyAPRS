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

## Product Shape

pyReporter should become a full APRS node system, not just a passive packet
viewer. The core runtime should be built around APRS station state, RF channel
state, APRS-IS state, and policy decisions. Transport implementations should
feed decoded AX.25 frames into that APRS runtime and accept outbound UI frames
from it.

Protocol fluency should target APRS Protocol Reference 1.0.1 plus the APRS 1.1
addendum and practical APRS 1.2 updates. See
[`aprs-protocol-target.md`](aprs-protocol-target.md).

Expected node roles:

- receive-only monitor
- local RF beacon/source
- object/item/weather/telemetry reporter
- APRS message endpoint
- RF digipeater with explicit policy
- RF-to-APRS-IS igate with explicit policy
- APRS-IS-to-RF gated message support with strict controls
- small web-administered field node for Raspberry Pi and micro-node hardware

## First Runtime Target

Dire Wolf KISS TCP should be the first runtime input. It keeps hardware
support broad across SHARI, DINAH, Masters RA/DRA, DigiRig Mobile, CM108/CM119,
and normal soundcard interfaces while pyReporter grows APRS-specific behavior.

## RF Backend Direction

The RF layer should keep the same practical nuance as pyBulletin:

- `kiss_tcp`: first-class path for Dire Wolf, soundmodem, and network KISS
  servers. This is the recommended first deployment path for Kits4Hams SHARI /
  SA818 systems and most soundcard interfaces.
- `kiss_serial`: hardware KISS TNCs and serial/Bluetooth TNCs.
- `afsk`: native Bell 202 userspace modem path copied or factored from
  pyBulletin only after the APRS runtime is stable.

Native AFSK should reuse pyBulletin's proven boundaries where possible:

- AX.25/HDLC framing helpers
- Bell 202 RX/TX audio path
- logical RF channel labeling
- PTT selectors such as serial RTS, GPIO/gpiochip, CM108/CM119 HID GPIO, and
  VOX/no-software-PTT operation
- doctor/test commands for audio/PTT readiness

The APRS runtime should not care whether a frame arrived from Dire Wolf, a
hardware KISS TNC, or native AFSK. It should receive decoded AX.25 frames tagged
with a logical port/channel and make APRS-specific decisions above that layer.

## Micro-Node Target

pyReporter should explicitly support small unattended nodes:

- Raspberry Pi plus Kits4Hams SHARI/SA818-style radio boards
- Pi plus USB soundcard, DigiRig, DINAH/PAUL, Masters RA/DRA, URI/RIM-style
  interfaces
- simple web setup/status for RF, APRS-IS, beaconing, and policy
- low dependency footprint for field deployment
- clear health checks for audio device, KISS socket, PTT path, station call,
  transmit policy, and APRS-IS connection state
