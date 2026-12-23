# PaperPanel Manager (preview 0.1.3)

The independent Manager runs as a normal systemd user service on the Linux Music host.
Home Assistant connects directly to it with a dedicated token, a pinned TLS certificate,
and an IPv4 source restriction. The original e-reader stays on port 8765 and has no access to the Manager API.
Do not expose either port to the internet. Only give trusted HA users access to the management entities.

## 1. Install on the existing Music host

Prerequisites: a working installation of Music 0.3.1 or later at ~/paperpanel-music, a persistent
.ha-token, Python 3.9+, openssl, Git and systemd user services. Install as the same
non-root user that runs Music. If you have not yet stored the HA token, run
python3 paperpanel.py ha-login from the Music directory before continuing.

Clone the public repository in a separate directory (do not clone over the existing installation):

```sh
cd ~
git clone https://github.com/sin7ek/paperpanel.git paperpanel-source
cd ~/paperpanel-source
sh manager/install.sh HA_IPV4
```

Replace HA_IPV4 with the actual IPv4 source address of Home Assistant as seen by
the NUC. The installer will print a dedicated Manager token and TLS SHA-256 fingerprint.
Keep them private; don't paste them in chat or commit them. Re-running the installer with
the same allowed IP preserves both. It does not replace existing Music code, config or tokens.

If PaperPanel is currently running in a terminal, stop it with Ctrl+C in that terminal.
Do not kill another service. Once the manual server is stopped:
```sh
systemctl --user start paperpanel-music.service
systemctl --user status paperpanel-music.service paperpanel-manager.service --no-pager
```
For boot without login, enable lingering once if needed:
```sh
sudo loginctl enable-linger "$USER"
```

The manager listens on HTTPS port 8766. The existing e-reader page is unchanged.
The Manager creates ~/paperpanel-manager/manager.json, cert.pem and key.pem.
To display the fingerprint and token again, run its local initialization command
with the same HA source IP:
```sh
python3 ~/paperpanel-manager/paperpanel_manager.py --init HA_IPV4
```

Changing the allowed HA IP or rotating the token requires a local edit to the private
manager.json and a manager service restart. Then remove/re-add the integration if the
connection settings changed. Never disable TLS verification.

## 2. Install in Home Assistant

In HACS, open Custom repositories, add https://github.com/sin7ek/paperpanel as
an Integration, and download the default branch (until releases are published).
Restart Home Assistant. Alternatively copy the complete custom_components/paperpanel
directory into HA's config/custom_components and restart.

Settings > Devices & services > Add integration > PaperPanel:
- Host: NUC IPv4 address
- Port: 8766
- Manager token: the token from step 1 (not the Home Assistant access token)
- TLS fingerprint: the SHA-256 hex fingerprint from step 1

The manager accepts connections only from its configured HA IPv4 address and only
using TLS with the matching token. A mismatched certificate will be rejected
by the integration. No certificate needs to be imported into HA.

## 3. Controls

The PaperPanel device exposes Music online, Music service state, Music version,
Manager version, last operation (with bounded recent event list), release check status,
Start Music, Stop Music, Restart Music, Check for updates, and Music update.
The separate agent remains available even when Music is stopped.

The Music update entity checks the latest stable GitHub release, not arbitrary branches
or commits. It requires the release asset paperpanel-music.zip and its GitHub-provided
SHA-256 digest. No stable release means no available update. An invalid or failed release
check instead shows an unknown latest version and an error in the release check sensor.
The update entity supports installing the latest verified version only.
Music must be online before installing. The manager preserves the four previous code
files and checks that Music responds after a restart. If installation fails, it
restores the previous files and starts them. An interrupted update is recovered
when Manager starts again. No configuration, Spotify token, HA token or cover is
included in the release payload or intentionally modified by Manager.
Only routine manager operations are shown in HA, not raw application logs or secrets.

Manager 0.1.3 and HA integration 0.1.2 are a preview; Music updates alone are
managed remotely in this milestone. Manager itself must be upgraded locally,
and the HA integration via HACS. Linux updates, reboot and unrestricted commands are not supported.
Profile creation, name/PIN/volume changes, additional speaker access, curated sources,
quiet hours and speaker protection are available via HA integration options with Music
0.3.3 and Manager 0.1.2. Spotify Web API OAuth still requires the local CLI. Profile
changes apply after manually restarting Music when no alarm is active. Manager 0.1.3 adds a read-only alarm overview for the optional [HA OS admin app](../paperpanel_admin/DOCS.md); it does not change Music. See
[schedules](SCHEDULES.md) and [media sources](MEDIA_SOURCES.md).

## Troubleshooting

- If HA cannot connect, check the manager status, allowed source address and fingerprint.
- If Music won't start, check whether a manually launched instance still owns port 8765.
- Local logs (don't share raw logs if they contain private data):
```sh
journalctl --user -u paperpanel-manager.service -u paperpanel-music.service -n 40 --no-pager
```
- The local manager rollback directory contains the previous four program files.
  If recovery is incomplete, inspect the service and pending marker locally before attempting another update.

## Release process (maintainer)

A Music tag vX.Y.Z matching the VERSION constant in paperpanel.py triggers
.github/workflows/release.yml, runs tests, and publishes the exact four-file
asset. GitHub calculates the release asset SHA-256 digest. Do not publish a release
tag whose asset has not been built successfully. HACS and Manager releases are
separate versioned components; the integration manifest version can be incremented
when HA integration changes. Music releases are published by the tested release workflow, either on a matching tag or manually via workflow dispatch (or a new Music version on main).
