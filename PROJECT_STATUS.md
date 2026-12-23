# Project Status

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

## Next
- Validate one-time alarm, radio/preset/local and MA speaker routing on actual NUC.
- Improve HA management UX: dedicated authenticated panel; optionally HA OS app
  with ingress, retaining integration for native entities. Confirm HA installation.
- Manager self-updates and rollback strategy; assisted Spotify OAuth; richer source
  browsing/search and automatic Radio Browser/MA discovery.
- Hardware buttons, more compatible readers, reconnect/suspend behavior and device-specific layout.
