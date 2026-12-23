# Setup

Requirements:

- Home Assistant OS with one of the supported architectures (amd64 or aarch64).
- PaperPanel Music 0.3.4 and Manager 0.1.4 or newer for profile discovery and OAuth. Music 0.3.7 or newer for repairing a Spotify entity reference.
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
- Spotify account discovery uses HA REST states, with a manual fallback for renamed
  entities or unavailable source lists. An exact HA friendly-name match can be
  preselected; check the chosen Connect destination. The HA integration account
  and Web API identity must be confirmed by the administrator, since HA state data
  does not reliably expose the Spotify account ID.
- Spotify's official Track Radio / recommendations API is unavailable to new
  development-mode apps. Music offers a shortcut to search existing playlists
  instead, which can be saved using the normal heart button.
- Radio Browser, TuneIn device presets and local audio must be checked on the
  actual speakers. Music Assistant and Navidrome remain manual-only sources.
- The UI is separate from the HACS integration; if needed copy existing
  Manager connection details into these app options once.

## Connect another Spotify account

1. Add the account to Home Assistant's Spotify integration, then choose its media
   player in Admin > Profiles. Select the physical speaker and Spotify Connect
   destination; an internal stable profile ID is generated automatically.
2. Open Spotify Web API under that profile. Use the Spotify Developer app's
   Client ID (the existing one is suggested), and register
   `http://127.0.0.1:8766/callback` exactly in the Spotify dashboard.
   In development mode, the account must be allowed in that Developer app.
3. Open Spotify in a new browser tab, sign in with the intended user, and approve.
   The browser's loopback destination may show a connection failure; copy its
   complete address back into Admin. No tunnel, public callback or new HA
   permissions are needed. Do not share that URL with anyone else.
4. Verify the automatically fetched Spotify account against the selected HA
   account. Stop Music using the explicit Admin action when no alarm is active
   or about to start, then confirm and save. This prevents a running Music
   process from overwriting the new token. Start Music yourself when finished.
   Existing Spotify tokens remain intact until confirmation; the pending setup
   expires after ten minutes. Older tokens without saved account metadata can
   be re-linked to show the actual Spotify display name.

Only the NUC holds access/refresh tokens and the PKCE verifier; the Admin only
receives the authorization URL/state and account identity. Never paste the
redirect URL in chat or GitHub.

## Repair a renamed HA Spotify entity

Open Admin > Profiles. A successful HA discovery marks an absent entity as
missing; an unavailable entity or failed discovery is shown separately.
Open **HA Spotify-entiteit wijzigen**, choose a free discovered Spotify media
player, and explicitly confirm that it belongs to the **same Spotify account**.
HA REST states do not prove the account identity. Never select a different
person's account here. The server checks the previous entity ID and revalidates
the selected unassigned candidate against current HA discovery. Physical
speakers configured in PaperPanel cannot be selected as accounts.

Only the entity reference is changed. The profile ID, Web API token, speaker
permissions, quiet hours and alarms remain unchanged. Restart Music manually
when no alarm is active or imminent. If an OAuth flow was already open, start
a fresh flow if needed. No automatic playback or service restart occurs.
