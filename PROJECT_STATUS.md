# Project Status

## Music v0.3.7 / HA OS Admin v0.1.2
- Repair renamed HA Spotify entity references from the Admin profile card. Live discovery, exact previous entity guard, explicit same-account confirmation; no inferred account identity or automatic token/restart/playback changes. Manager v0.1.4 is compatible.

## Music v0.3.6
- Isolate stale default HA entity IDs during startup with an existing valid HA token. Identify the missing entity explicitly, never guess a replacement; retain strict authentication and alarm checks.

## Music v0.3.5
- On-demand Spotify Connect refresh and supported physical speaker wake on manual playback; exact room confirmation, no fallback, quiet-hour checks. Hardware wake still needs validation. No change to unattended alarms.

## Music v0.3.4 / Manager v0.1.4 / HA OS Admin v0.1.1
- HA media-player discovery via the existing NUC HA token; Connect output
  selection, stable generated IDs, legacy IDs unchanged.
- Assisted Spotify PKCE from Admin, no SSH or public callback. Paste loopback
  return URL, verify Spotify identity, stop Music before saving credentials.
- Radio playlist search shortcut (not Spotify-generated Track Radio).
- Automated tests with mocked HA/Spotify; live OAuth and E Ink layout still
  need validation.

## Music v0.3.3
- Dependency-free legacy-browser front end and optional systemd user service.
- Spotify via Home Assistant, direct Spotify search/favorites, list/grid views,
  profile selection, per-profile allowed speakers and optional PINs.
- Alarm calendar: dated one-off or repeating weekdays, storage migration without
  changing existing repeating alarms, quiet hours, overlap warnings, reservation,
  configurable volume ramp/duration/snooze. No missed-event catch-up.
- Curated extra sources (Radio Browser, device presets, local audio, selected MA
  playlists including Navidrome). Radio/preset/local alarms require physical
  speaker feedback; MA manual playback only. Offline ambient generator.
- Tested on Sony E Ink: previous basic Spotify playback, search, sorting and themes.
  New alarm/source/HA options require live validation; do not test while asleep.

## Manager / HA integration v0.1.2
- Separate authenticated TLS agent and source IP restriction; HA lifecycle,
  status/version sensors and Music update entity.
- Stable release metadata and pinned SHA-256 asset digest, small allowlisted ZIP,
  version/compile checks, previous-code backup and recovery. No system-wide
  updates or shell execution.
- HA options manage quiet hours, protected speakers, profiles, names, PINs, volume
  limits and curated sources. Restart Music manually after profile changes.
- Local tests cover scheduler, authorization, settings, TLS client and updater.
  Existing user deployment confirmed prior manager/integration, new options
  still require a live HA check.

## HA OS Admin app v0.1.0 / Manager 0.1.3
- Installable app repository, ingress-only administrator sidebar, independent
  password, expiring sessions and pinned TLS connection to existing Manager.
- Dashboard and existing administrative settings in one responsive interface;
  no general SSH, HA Core/Supervisor or host permissions.
- Read-only alarm overview via Manager; Music 0.3.3 unchanged.
- See paperpanel_admin/DOCS.md; needs live HA OS installation/ingress validation.

## Next
- Validate one-time alarm, radio/preset/local and MA speaker routing on actual NUC.
- Validate HA app build and ingress on actual HA OS; extend alarm editing through the running Music scheduler, not a separate file writer.
- Manager self-updates and rollback strategy; richer source
  browsing/search and automatic Radio Browser/MA discovery.
- Hardware buttons, more compatible readers, reconnect/suspend behavior and device-specific layout.
