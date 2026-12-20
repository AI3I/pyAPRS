# Installation

How to install pyAPRS on a Linux host with systemd: a Debian or Raspberry Pi
OS machine (the suite's own nodes run Debian 13 on Raspberry Pi 3B+ and on
VMs), or Fedora/RHEL-family. pyCluster, pyPBBS and pyAPRS install the same
way and pull in the same baseline packages.

## Requirements

- systemd, root access (`sudo`)
- Python 3.10 or newer (installed if the distribution offers it)
- Internet access during install, for packages and the GitHub checkout
- For radio use: a sound-card TNC (for example a Kits4Hams SHARI/SA818 board's C-Media
  USB audio) driven by Dire Wolf, or another KISS TNC

## Quick install

```bash
sudo git clone https://github.com/AI3I/pyAPRS.git /usr/src/pyAPRS
cd /usr/src/pyAPRS
sudo ./deploy/install.sh
```

Installing from `/usr/src/pyAPRS` also sets up console upgrades (see
`upgrades.md`). At a terminal, the installer offers to put pyAPRS behind
nginx at the end (optional; see `web-and-nginx.md`).

The installer prints where it saved the first SysOp sign-in:
`/root/pyaprs-initial-sysop.txt` (readable by root only).

## What install.sh does

1. Installs missing packages (next section), and sets up time
   synchronization if none is running.
2. Creates the `pyaprs` system user and group (added to the `dialout`, `audio` and `lock` groups for radio hardware, plus `video` group access to the Pi firmware (`vcgencmd`) for node-health telemetry).
3. Copies the application to `/opt/pyAPRS` and installs a starter
   `config/pyaprs.toml` only if there is none (your config is never
   overwritten).
4. Installs and enables the systemd units: `pyaprs.service`, plus
   `pyaprs-upgrade.path`/`.service` for console upgrades.
5. Installs logrotate rules.
6. Starts pyAPRS and checks that its listeners answer (`/api/health` on the
   console and public listeners).
7. Records what was installed in `/opt/pyAPRS/data/deployment-state.toml`.

## Packages

All three apps install the same baseline, and only what is missing, on both
install and upgrade:

| Debian / Raspberry Pi OS | Fedora / RHEL | Why |
|---|---|---|
| `python3` | `python3` | Runs pyAPRS |
| `rsync` | `rsync` | Copies the application tree |
| `git` | `git` | Source checkout and console upgrades |
| `ca-certificates`, `curl`, `openssl` | same | HTTPS to GitHub and APIs, certificates |
| `sudo` | `sudo` | Service control helpers |
| `tar`, `gzip` | same | Pre-upgrade backups |
| `iproute2`, `procps` | `iproute`, `procps-ng` | Health and port checks |
| `sqlite3` | `sqlite` | Inspecting the database |
| | `policycoreutils` | SELinux file contexts |
| `chrony` (only if no time sync runs) | same | Accurate UTC timestamps |

**Radio hosts** also get Dire Wolf and its helpers:

| Debian | Fedora | Why |
|---|---|---|
| `direwolf` | `direwolf` | Software TNC (KISS TCP on port 8001) |
| `alsa-utils` | `alsa-utils` | Setting and saving audio levels |
| `libhamlib-utils` | `hamlib` | `rigctl` PTT, used by SHARI boards |
| `python3-serial` | `python3-pyserial` | Programming SA818 radios |

A host counts as a radio host when it has a sound card. Override with
`PYAPRS_WITH_RF=1` (always) or `PYAPRS_WITH_RF=0` (never), for example
`sudo PYAPRS_WITH_RF=0 ./deploy/install.sh` on a VM. Radio packages are
optional: if one cannot be installed, the install continues and says so.

Set `PYAPRS_PKG_AUTO_INSTALL=0` to manage all packages yourself.

Radio hosts also get the `sa818` tool and `sa818.service` for SA818 modules
(Kits4Hams SHARI micro nodes); see [sa818.md](sa818.md).

Dire Wolf's own configuration (`direwolf.conf`, PTT method, audio device,
`MYCALL`) is per-station and is not written by the installer. The console's
Dire Wolf panel reads it and warns about common conflicts.

## Ports

| Port | What |
|---|---|

| 8080 | SysOp console (`[web]`) |
| 8081 | Public pages (`[public_web]`) |
| 8001 | Dire Wolf KISS TCP (radio hosts) |

Both web listeners default to `127.0.0.1`. See `web-and-nginx.md` to open
them on the LAN or publish them through nginx.

## Other scripts

| Script | Purpose |
|---|---|
| `deploy/upgrade.sh` | Upgrade in place (see `upgrades.md`) |
| `deploy/repair.sh` | Re-apply files, units and permissions without changing versions |
| `deploy/doctor.sh` | Report service, listener and nginx health |
| `deploy/setup-nginx.sh` | nginx on 80/443 with optional TLS (see `web-and-nginx.md`) |
| `deploy/uninstall.sh` | Remove pyAPRS (`KEEP_DATA=1 KEEP_CONFIG=1` keep your data and config) |

## Useful environment variables

| Variable | Default | Meaning |
|---|---|---|
| `PYAPRS_APP_DIR` | `/opt/pyAPRS` | Where pyAPRS is installed |
| `PYAPRS_SOURCE_ROOT` | `/usr/src/pyAPRS` | Git checkout console upgrades use |
| `PYAPRS_WITH_RF` | `auto` | Radio packages: `auto`, `1`, `0` |
| `PYAPRS_PKG_AUTO_INSTALL` | `1` | `0` skips all package installs |
| `PYAPRS_BACKUP_DIR` | `/root/pyaprs-backups` | Pre-upgrade backups |
| `PYAPRS_BACKUP_KEEP` | `5` | Backups kept per kind (`0` = all) |
