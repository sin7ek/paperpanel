# Setup

Requirements:

- Home Assistant OS with one of the supported architectures (amd64 or aarch64).
- PaperPanel Music 0.3.3 and Manager 0.1.2 or newer on the NUC; Manager 0.1.3
  enables the alarm overview.
- The NUC Manager must already have been authorized for the actual HA source IP.
- You need the Manager token and exact SHA-256 TLS certificate fingerprint
  printed by its installer. Do not copy these into GitHub or public messages.

In HA, go to Settings > Apps > Install app > Repositories and add
`https://github.com/sin7ek/paperpanel`. Install **PaperPanel Admin**. The first
install builds its container locally; this may take a few minutes.

## Configure

Fill in the app's Configuration page:

| Option | Value |
|---|---|
| manager_host | NUC IPv4 address |
| manager_port | Manager HTTPS port (default 8766) |
| manager_token | Existing Manager token |
| manager_fingerprint | Exact Manager TLS SHA-256 fingerprint, not a HA token |
| admin_password | New separate private passphrase, at least 12 characters |
| music_port | Music web port, default 8765 |

Save, start, and enable "Show in sidebar". Open PaperPanel in the sidebar and
unlock with the separate admin password. If necessary restart the app after
changing options. The session expires after 30 minutes idle or 8 hours maximum.
The app only accepts connections from the Supervisor ingress proxy
(172.30.32.2). The sidebar item is administrator-only. Because sidebar visibility
alone is not a full authorization check, the additional app password is required.

The connection to the NUC is HTTPS. The app verifies the pinned certificate
before sending the token; no plaintext fallback or certificate-ignore switch.
The app has no directly exposed port, no arbitrary command endpoint and no
HA/Supervisor admin API permissions. Use HTTPS for access to Home Assistant,
especially when accessing remotely. HA app configuration (and backups containing
it) contains credentials: protect access to HA backups and admin settings.

If pairing fails, verify the existing Manager token/fingerprint and the source
IP observed at the NUC. Do not disable the Manager IP restriction, expose port
8766 externally, or use an unrelated HA API token.

## Upgrade Manager without changing Music

On the existing NUC clone, as the normal Music/Manager user:

```bash
cd ~/paperpanel-source
git pull --ff-only
sh manager/install.sh HA_IPV4
```

Replace HA_IPV4 with the already allowed actual HA IP. Re-running the installer
preserves the Manager token, certificate, Music files, profile configurations
and alarms. It restarts Manager, not Music. Do not start/restart/update Music
while an alarm is active or about to start.

## Current limitations

- Music update checks/download/rollback remain on the existing NUC Manager.
  The HA App itself is updated from the HA App store; Manager upgrades remain
  a local NUC step. This app does not update Debian or reboot the NUC.
- Profile modifications need a manual Music restart. Changing quiet hours and
  sources uses the existing validated settings API.
- Alarm overview is read-only. Alarm creation, editing, snooze, and stop remain
  on the Music display so the running scheduler retains exclusive write access.
- Spotify OAuth account linking remains local on the NUC. HA entity discovery
  is not automatic here; enter the correct media player entity ID, and the
  exact Spotify Connect destination name.
- Radio Browser, TuneIn device presets and local audio must be checked on the
  actual speakers. Music Assistant and Navidrome remain manual-only sources.
- The UI is separate from the HACS integration; if needed copy existing
  Manager connection details into these app options once.
