# PaperPanel Manager — Home Assistant architecture

## Goal

Manage the PaperPanel installation on its existing Linux host from Home Assistant, without needing SSH for routine PaperPanel operations. The E Ink client remains a minimal, independent, child-friendly controller.

## Proposed components

- **Home Assistant custom integration** (future HACS distribution): config flow for the manager host and a dedicated admin credential; device and entities for version, availability, service state and updates. A dedicated admin-only management view can be added for configuration.
- **PaperPanel manager agent** on the Linux host: a separate, least-privilege systemd user service. It must remain available when the music server is stopped. It exposes a narrowly scoped authenticated API for PaperPanel configuration and lifecycle operations.
- **PaperPanel music server**: serves the E Ink UI and controls playback. No administrative endpoints or manager credentials are exposed to the E Ink client.

## First milestones

1. **Connection and diagnostics:** connect integration to a selected host; show versions, availability, service health, latest stable release and recent bounded/scrubbed service logs.
2. **Lifecycle and release updates:** start, stop, restart only PaperPanel; Home Assistant update entity with installed/latest versions, release notes, explicit installation and update progress. Use published stable release artifacts; optionally select a separate preview channel.
3. **Profiles and speakers:** create/edit/delete profiles, set default and permitted speakers selected from Home Assistant media players, volume limits and optional PINs. Keep existing OAuth tokens on the NUC and do not expose them to the UI. Protect adult profiles independently of the manager account.
4. **Account linking and providers:** assisted Spotify authorization for each profile, followed by Music Assistant and selected Navidrome playlists. Actual redirect/account flow requires provider-specific validation.

## Update safety

- Never pull or execute an arbitrary shell command received from HA. The agent has only predefined PaperPanel actions.
- Do not silently update Debian, reboot the host, or restart other projects. Those are different administrative operations.
- Only accept authenticated admin requests; the agent is not accessible to the public internet. Restrict its network access to HA where possible and use TLS or a trusted encrypted connection for admin credentials.
- Fetch only from the configured PaperPanel release repository and verify the selected artifact against a trusted release manifest/digest. A preview channel is opt-in.
- Keep configuration, PIN hashes, credentials and cover caches outside the replaced code directory. Back up persistent data before a migration.
- Stage an update, validate it, retain the previous known-good version, restart the PaperPanel service, and verify health/version. Roll back automatically if validation or startup fails.
- Report progress and failure reasons; prevent concurrent updates. Do not silently replace modified files or downgrade.
- Never grant unrestricted SSH, passwordless root, or generic sudo permissions to Home Assistant. The agent runs under the existing unprivileged user and only operates the PaperPanel user service.

## Delivery order

Establish the agent and a minimal HACS integration with connection/status and a PaperPanel update entity before building the full settings panel. Test against a simulated host, then the actual NUC. Keep the existing music server functional and migrate its local configuration without publishing it.

This document is a design/roadmap, not an implemented manager.
