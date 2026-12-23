# Project Status

## Music v0.3.2

The Python music server, dependency-free legacy-browser front end and optional systemd user service live at the repository root. Spotify via Home Assistant, direct Spotify search and favorites, list/grid views, profile selection, per-profile allowed speakers and optional PINs.

Validated on a Sony legacy E Ink browser: basic playback, Spotify search, library sorting, themes and graphical controls. Multi-account OAuth, profile PINs and alternate speaker playback have automated test coverage but need further real-world validation.

## Manager / HA integration v0.1.1 preview

- Separate authenticated TLS agent and source IP restriction; HA config flow and a device with lifecycle buttons, status/version sensors and Music update entity.
- Stable release metadata and pinned SHA-256 asset digest, small allowlisted ZIP, version/compile checks, previous-code backup and recovery. No system-wide updates or shell execution.
- Tests use temporary directories, real local TLS, and simulated systemd/release operations; the HA integration still needs validation in a live Home Assistant instance and first real GitHub release install.
- See docs/SETUP_MANAGER.md and docs/SCHEDULES.md. Music alarms, opt-in speaker protection and quiet-hours settings are implemented; live hardware validation remains required.

## Next

- Validate on live NUC and HA; release an end-to-end tested Music update.
- Manage profiles, optional PINs, default speaker and permitted speaker list via HA.
- Discover/select HA media players; individual volume limits and assisted Spotify authorization.
- Manager upgrade strategy and enhanced sanitized diagnostics.
- Music Assistant and selected Navidrome playlists.
- Radio Browser, TuneIn-compatible WiiM presets and local rights-cleared/locally generated ambient soundscapes as alarm and playback sources.
- Hardware buttons, more compatible readers, reconnect/suspend behavior and device-specific layout.
