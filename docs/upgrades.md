# Upgrades

pyAPRS upgrades the same way pyCluster does: from the SysOp console with one
button, or from a shell with `deploy/upgrade.sh`. Both paths take a backup
first, put back whatever was running if something fails, and check that
pyAPRS answers again before calling the upgrade done.

Upgrades come only from pyAPRS's own GitHub repository
(`https://github.com/AI3I/pyAPRS`), through the `origin` of the source
checkout described below.

## Releases and versions

- The running version is `__version__` in `src/pyaprs/__init__.py`, shown in
  the console and in `GET /api/health`.
- A release is a git tag `vMAJOR.MINOR.PATCH` (for example `v1.0.1`) on the
  commit whose `__version__` is that version.
- The console offers an upgrade when the newest `v*` tag on GitHub is newer
  than the running version. With no tags yet, it reports "No releases are
  tagged yet." and the button has nothing to install.

To cut a release (maintainers):

```bash
# 1. bump __version__ in src/pyaprs/__init__.py, commit, push
git tag v1.0.1
git push origin v1.0.1
# 2. optional: publish a GitHub release for the tag
```

## One-time setup on each node: the source checkout

Console upgrades run from a git checkout of pyAPRS that only root can change.
The default place is `/usr/src/pyAPRS`:

```bash
sudo git clone https://github.com/AI3I/pyAPRS.git /usr/src/pyAPRS
sudo git -C /usr/src/pyAPRS checkout v1.0.1        # the release you run
sudo /usr/src/pyAPRS/deploy/upgrade.sh             # installs from it and wires the units
```

Running `upgrade.sh` (or `install.sh`) from that checkout points the upgrade
worker at it. The checkout must:

- be owned by root and not group/world-writable, along with every folder
  above it (the worker runs as root and refuses anything else);
- have no local changes (`git status` clean); the console disables the
  button and says why otherwise;
- reach GitHub over HTTPS (to list and fetch tags).

The console's Source line shows which checkout it found and whether it is
usable. A different location works too: set `PYAPRS_SOURCE_ROOT` when running
`upgrade.sh`, or run it from that checkout.

A plain copy of the source (no `.git`, for example an rsync of a working
tree) can still be installed with `sudo ./deploy/upgrade.sh`; it does not
repoint the console's upgrade worker away from `/usr/src/pyAPRS`.

## Upgrading from the console

Open the console, then **Runtime → Service → Software Upgrade**.

1. **Check for upgrade** asks GitHub for the newest release and shows the
   running version, the newest tag on GitHub, the source checkout, and the
   log path.
2. **Upgrade now** queues the upgrade and asks you to confirm. The
   console only writes a request file; it never runs anything as root.
3. The upgrade runs, pyAPRS restarts, and the console reconnects. The status
   line shows "Upgrading now" while it runs, then the result.

Behind the button:

| Piece | Role |
|---|---|
| `/opt/pyAPRS/data/upgrade-request.json` | Request written by the console |
| `pyaprs-upgrade.path` | systemd path unit that notices the request |
| `pyaprs-upgrade.service` | Root-only one-shot worker (`scripts/run_upgrade_request.py`) |
| `/usr/local/libexec/pyaprs-check-upgrade-source` | Pre-check: the checkout and its parents are root-owned, nothing writable or symlinked |
| `/opt/pyAPRS/data/upgrade-status.json` | State shown in the console (`running`, `complete`, `failed`) |
| `/opt/pyAPRS/logs/upgrade.log` | Full log of every console upgrade |

The worker fetches tags, checks out the newest release newer than the
running version, and runs that release's `deploy/upgrade.sh`. Because it is
its own systemd unit, restarting pyAPRS does not interrupt it.

## Upgrading from a shell

```bash
cd /usr/src/pyAPRS
sudo git fetch --tags origin
sudo git checkout v1.0.1
sudo ./deploy/upgrade.sh
```

## What upgrade.sh does

1. Installs any missing packages (see `installation.md`) and refreshes the
   release tags.
2. Records which pyAPRS services are running and arms recovery: if any later
   step fails, those services are started again before the script exits.
3. Stops pyAPRS and writes a backup of `config/`, `data/` and `logs/` to
   `/root/pyaprs-backups/upgrade-preflight_<UTC time>.tar.gz`. The newest five
   are kept (`PYAPRS_BACKUP_KEEP` changes that; `0` keeps all).
4. Copies the new code into `/opt/pyAPRS`, never touching your config, data or
   logs, and refreshes the systemd units, logrotate.
5. Restarts pyAPRS and checks the console and public listeners answer within 45 seconds.
6. Writes `/opt/pyAPRS/data/deployment-state.toml` (version, commit, where it
   came from) and clears any old console upgrade status.

## Restoring a backup

```bash
sudo systemctl stop pyaprs
cd /opt
sudo tar -xzf /root/pyaprs-backups/upgrade-preflight_<time>.tar.gz
sudo systemctl start pyaprs
```

This restores config, data and logs as they were before that upgrade. To go
back to the older code as well, check out the older tag in `/usr/src/pyAPRS` and run
`sudo ./deploy/upgrade.sh` again.

## Troubleshooting

| What you see | What it means |
|---|---|
| "not a git checkout; console upgrades are off" | No checkout at `/usr/src/pyAPRS`; do the one-time setup |
| "must be owned by root and not writable by others" | Fix ownership: `sudo chown -R root:root /usr/src/pyAPRS && sudo chmod -R go-w /usr/src/pyAPRS` |
| "has local changes" | Someone edited the checkout; `sudo git -C /usr/src/pyAPRS status`, then commit elsewhere or `sudo git -C /usr/src/pyAPRS checkout -- .` |
| "Could not check GitHub" / a git error under Releases | The node cannot reach GitHub; check DNS and HTTPS egress |
| "The last upgrade failed" | Read `/opt/pyAPRS/logs/upgrade.log`; services that were running were restarted |
| Upgrade never starts | `systemctl status pyaprs-upgrade.path pyaprs-upgrade.service` |
