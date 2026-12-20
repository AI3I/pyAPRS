# Changelog

All notable changes to pyAPRS should be recorded here.

## Unreleased

## 1.0.1 - 2026-12-20

First tagged release.

- Split the web interface onto two listeners, as in pyCluster and pyPBBS: the SysOp console and admin API on `[web]` (default port 8080, was 8090) and the public pages on the new `[public_web]` section (default 8081). Behind nginx the console is at `/sysop/`; the admin API never answers on the public listener (`docs/web-and-nginx.md`).
- Replace `deploy/setup-nginx.sh` with the script shared by the suite: `/sysop/` and the public pages on every hostname, optional `--sysop-host`, TLS modes `none`, `self-signed` and `letsencrypt`, rollback on failure, and reuse of an existing Let's Encrypt account. Interactive installs offer to run it.
- Add console upgrades (Runtime, Service, Software Upgrade): a root-only systemd worker installs the newest tagged release from GitHub from a root-owned checkout in `/usr/src/pyAPRS`. `deploy/upgrade.sh` now takes a backup first, restores running services on failure, and checks both listeners answer (`docs/upgrades.md`).
- Add an SA818 tab for the radio module on Kits4Hams SHARI micro nodes: read the radio and program frequency, tones, squelch, bandwidth, volume and filters, saved to `/etc/sa818.conf` only when the module accepts every setting. Installs the shared `sa818` tool and `sa818.service` on radio hosts (`docs/sa818.md`).
- Install the package baseline shared with pyCluster and pyPBBS on install and upgrade, plus Dire Wolf, ALSA tools, Hamlib and pyserial on radio hosts, and a time-sync service when none runs (`docs/installation.md`).
- Load the Dire Wolf panel whenever the RF/KISS tab opens, including after a reload.
- Reorder the console sidebar to match the suite, merge the Runtime tab's duplicate APRS pane into the Runtime pane, and keep buttons at their natural width.
- Report the real version in the APRS-IS login line instead of a fixed `1.0.0`.

Upgrading an older install: set `[web] port = 8080` and add `[public_web]` (see `docs/web-and-nginx.md`), then point any nginx site at the new ports or re-run `deploy/setup-nginx.sh`.
