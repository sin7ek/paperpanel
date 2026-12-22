# Project Status

## Current baseline: Music v0.3.1

The Python music server, dependency-free legacy-browser front end and optional systemd user service live at the repository root. The current build supports Spotify via Home Assistant, direct Spotify search and favorites, list/grid views, profile selection, per-profile allowed speakers and optional PINs.

Validated on a Sony legacy E Ink browser: basic playback, Spotify search, library sorting, themes and graphical controls. Multi-account OAuth, profile PINs and alternate speaker playback have automated test coverage but need further real-world validation.

## Planned next: PaperPanel Manager / Home Assistant

- Separate administrator UI; do not expose management actions in the child-facing E Ink interface.
- Manage profiles, optional PINs, default speaker and permitted speaker list.
- Discover and select Home Assistant media player entities; configure individual volume limits.
- Account connection status and assisted Spotify authorization.
- Service status, version information and update workflow.
- Consider a Home Assistant custom integration with a dedicated admin panel; design and validate authentication before exposing management operations.
- Keep the Linux backend independently deployable and the E Ink client lightweight.

## Later

- Music Assistant and selected Navidrome playlists.
- Hardware buttons and support for additional compatible e-readers.
- Reconnect/suspend behavior and device-specific layout refinement.

No Home Assistant integration/add-on is included yet. A future HACS-compatible integration can live under `custom_components/paperpanel/`, if that approach is selected.
