# Quiet hours and alarms (Music 0.3.3 / Manager & HA integration 0.1.2)

This is an alarm preview. Test a new alarm while awake and present in the
room. A missed alarm is deliberately skipped rather than caught up after a
restart, loss of HA connectivity, or a long scheduling delay. PaperPanel is not
a guaranteed replacement for an independent alarm clock. The NUC, HA, Spotify
and the selected speaker must be available.

## Install / update

Music uses the existing Manager update entity and four-file stable release asset.
The Manager itself still requires a local update: from the existing repository
clone run git pull --ff-only and sh manager/install.sh HA_IPV4. Preserve the same
source IP, TLS certificate, token and config. Update the PaperPanel integration
via HACS and restart HA. If the Music release has not been published yet, the
release workflow can be run manually from GitHub Actions. Do not copy private
data into the repository or manually interrupt a Music update.

## Quiet hours

In HA Settings > Devices & services > PaperPanel > Configure, choose:
- Profile settings: role child or parent, daily time windows separated by commas
  (20:30-07:00, for example), and the parent override toggle. A child defaults
  to 20:30-07:00. A parent has no profile window if you clear the quiet-hours
  field. Parent override begins OFF and may only be explicitly enabled if that
  profile has a PIN. It does not bypass the parent's own profile quiet hours.
- Speaker protection: choose a physical speaker configured in PaperPanel.
  Protection is OFF by default. Switch it on for any known speaker and set
  independent daily time windows. A protected speaker is guarded even from
  other profiles unless an opted-in, PIN-protected parent has the confirmed
  Spotify session on that speaker.
- Time zone: IANA time zone, default Europe/Amsterdam. Check it before scheduling.

Daily windows can cross midnight, and multiple distinct windows are supported.
Equal start and end times are rejected. Settings apply to subsequent commands
without restarting Music. Profile quiet hours block PaperPanel controls that
could start or modify playback. For profile quiet hours, the watcher pauses the
matching Spotify output; for explicitly protected speakers it also attempts to
pause other input types if the speaker reports that it is playing. Checks run
approximately every 20 seconds, subject to HA connectivity, so external clients
may start briefly before a pause. This is not a network-wide parental-control
guarantee. No music is automatically resumed at the end of quiet hours.

Admin settings are stored in schedule-settings.json. The Manager calls Music's
fixed local CLI under the existing TLS/token/IP authorization; the child web
interface cannot change policy. A malformed policy blocks new playback commands.
For local troubleshooting:
```sh
cd ~/paperpanel-music
python3 paperpanel.py schedule-settings get
```
This returns the non-secret settings only. Configure via HA preferably; the
local set operation accepts a complete JSON object under the normal NUC user.

## Alarm setup on the e-reader

Choose your profile and speaker, then Wekker > Nieuwe wekker. Set name, time
(HH:MM), one-time date or repeating weekdays, and enabled state. New alarms
default to one-time tomorrow; existing alarms stay recurring. On the next screen:
- Pick a playlist or configured extra source from the profile's library. Use “Maak gekozen bron standaard”
  to save the default for this profile/speaker. Select the default option for an
  alarm that should use the current default.
- Or choose Laatste muziek: resume if Spotify is paused on the confirmed speaker.
- Target volume 1–100%, limited by the profile's existing maximum. Default 20%.
- Ramp length 1–60 minutes; default 10 minutes.
- Total playback duration (at least the ramp, max 180 minutes); default 30 minutes.
- Snooze 1–120 minutes; default 10 minutes. A snoozed alarm restarts softly from zero
  if its speaker remains safe and available, and never starts inside quiet hours.

The confirmation page warns about quiet windows and nearby alarms, including how
many minutes earlier/later. A changed conflict requires another confirmation.
All alarms are stored locally in alarms.json (mode 0600), resolved by actual HA
speaker entity, with an additional guard for shared Spotify accounts. Different
alarms in the existing shared child profile can have separate names.

## Arbitration

The first alarm reserves the physical speaker for its volume ramp. If it is
snoozed, its reservation continues through the snooze and the next ramp.
Another scheduled alarm during a reservation is skipped, not delayed.
At exactly the same time the first-created alarm wins. A later alarm after the
first ramp may take over playback *owned by that previous alarm*, if the new
Spotify output is preconfirmed. It never interrupts arbitrary ongoing music.
If no alarm takes over, the first alarm pauses at the end of its configured
duration. An explicit manual playback/volume action cancels alarm management
and snooze on that speaker/account.

## Safety guardrails and limitations

- No alarm starts just because Music starts, and no missed alarms catch up.
  Alarm occurrences are claimed persistently ahead of HA playback
  calls; duplicate local wall-clock occurrences (DST fall-back) are rejected.
- No unattended Spotify Connect source transfer. The intended Spotify output
  must already be selected/confirmed, and the speaker must report available
  with controllable volume. If not, the alarm is skipped.
- Physical volume must read zero before playing; it is rechecked just after
  starting. An unexpected volume rise during startup aborts the alarm. This
  depends on accurate HA status and cannot guarantee silence if a device
  independently restores volume before reporting it.
- A quiet boundary blocks new play actions; the watcher only pauses. A snooze
  does not survive Music restart. An already playing alarm can continue at its
  current volume if the NUC loses power; the volume ramp and end timer then stop.
- Profile permissions are only as strong as existing PINs and HA access.
  Profile and speaker configuration remains administrator-only.
- Spotify and legacy E Ink browser hardware must be validated in real use;
  automated tests simulate speaker responses and clock.
- Radio Browser, TuneIn-compatible presets and local ambient sounds are experimental
  alarm providers; see [media sources](MEDIA_SOURCES.md). Music Assistant is manual-only.
- One-time alarms are disabled when finished, skipped, stopped, or missed; snooze
  keeps the occurrence active until it ends. An enabled one-time alarm must be future-dated.
- The first write after upgrade can migrate stored alarms to the new schema. Older
  Music versions reject newer alarm/source records (fail closed). Back up private
  alarms.json and schedule-settings.json before updating if rollback is needed.

Never commit schedule-settings.json, alarms.json, config.json or token files.
