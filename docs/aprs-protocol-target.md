# APRS Protocol Target

pyReporter should speak APRS as a node, not merely display packet text.

## Specification Baseline

Implementation target:

1. APRS Protocol Reference 1.0.1 as the base packet grammar.
2. APRS 1.1 addendum as the compatibility baseline for real deployed APRS.
3. APRS 1.2 addendum/proposals where behavior is implemented by deployed
   clients, digipeaters, igates, trackers, and weather stations.
4. APRS 1.3 proposal material as a watch list, not a required conformance
   target until there is clearer deployment consensus.

The APRS.org 1.1 page says the 1.1 addendum represents the finalized state
through July 2004 and points post-2004 updates to the 1.2 addendum/proposals.
The APRS.org 1.2 page lists updates after 1.1 and also notes 1.3 proposal
material. Treat 1.2 as the current practical interoperability target.

## Required Parser Fluency

The parser/runtime should handle or explicitly classify:

- normal, timestamped, compressed, and ambiguous positions
- Mic-E position and Mic-E capability/type codes
- status packets
- APRS messages, ACK/REJ, reply-ACK behavior, bulletins, and announcements
- objects and items, including kill/ownership behavior
- weather reports and weather extensions
- telemetry, including expanded 1.2 value range handling
- station capabilities
- queries
- third-party packets
- user-defined packets
- raw GPS and legacy weather formats as recognized compatibility inputs
- symbol table, overlay, SSID, TOCALL, and destination/version identifiers
- frequency-in-packet and local information conventions
- high precision `!DAO!` extension
- APRS-IS gating policy details

## Required Node Behavior

Configuration and runtime behavior should eventually cover:

- receive-only monitor
- RF beacon/source
- digipeater with New-N/WIDE policy controls
- RF-to-APRS-IS igate
- controlled APRS-IS-to-RF message gating
- weather station reporting
- telemetry reporting
- object/item origination and management
- message endpoint with retry/ack handling
- remote KISS/monitor outputs where appropriate

## WX3in1-Inspired Feature Backlog

Microsat WX3in1 Mini-class devices are useful practical targets for pyReporter
because they combine APRS client, digipeater, iGate, weather, and monitor roles
in one node. Feature parity should be approached as operator-visible modules:

- standalone APRS digipeater decisions with checksum validation, anti-flood,
  path checking, regional aliases, max-hop limits, and allow/deny filters
- RF-to-APRS-IS iGate with passcode generation, radius/server filter helpers,
  reconnect status, and visible packet counters
- controlled APRS-IS-to-RF forwarding for messages first, with explicit range,
  addressee, heard-station, and RF-safety gates before anything is transmitted
- generated APRS beacons and objects with interval, path, symbol, and manual
  one-shot transmit controls
- weather station reporting from serial/TCP/UDP/file/manual sources, with APRS
  weather packet generation and optional internet upload metadata
- APRS-IS and RF message views, including message ACK/REJ/reply-ACK handling
  before any automated repeat behavior is enabled
- KISS/network monitor outputs for local tools, including RF-to-TCP monitor
  mode and eventually bidirectional KISS if a safe transmit path is configured
- runtime diagnostics for every module: enabled, running, connected, last
  frame, packet counts, decode errors, reconnects, and last error

## Safety Rules

Features that transmit on RF or gate traffic between APRS-IS and RF must remain
disabled by default. Do not enable digipeating, beaconing, APRS-IS-to-RF, or
non-message gating without explicit configuration and visible status.
