# PaperPanel Admin

A Home Assistant OS app for the PaperPanel Music server. It provides an
authenticated sidebar management panel while the NUC continues to run Music
and its alarm scheduler independently. The existing PaperPanel HACS integration
remains useful for native HA sensors, buttons, update entities and automations.

- Music service health, release checks, update, start, stop and restart
- Profile, PIN, volume-limit and speaker permissions
- Quiet hours, speaker protection and opt-in parent override
- Curated radio, speaker presets, local media and Music Assistant sources
- Read-only overview of stored alarms (Manager 0.1.3 or later)

This preview is for HA OS, not HA Container. It does not expose a LAN port,
mount the HA configuration, request Supervisor/Core APIs or run SSH commands.
See [DOCS.md](DOCS.md) for pairing and limitations.
