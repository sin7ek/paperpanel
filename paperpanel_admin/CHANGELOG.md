# Changelog

## 0.1.2

- Toon de exacte Spotify-entiteit per profiel en maak onderscheid tussen ontbrekend, niet beschikbaar en niet gecontroleerd.
- Herstel een gewijzigde HA Spotify-entiteit met live selectie en expliciete bevestiging van hetzelfde account. Behoud profiel-ID, tokens, speakers, stille uren en wekkers.
- Music 0.3.7 vereist; Manager 0.1.4 blijft ondersteund. Music handmatig herstarten.

## 0.1.1

- HA media-player discovery, Spotify Connect source choices and automatic internal IDs.
- Assisted Spotify PKCE linking, account confirmation and per-profile token storage.
- Requires Manager 0.1.4 and Music 0.3.4. No automatic Music restart or playback.

## 0.1.0

- Initial standalone HA OS application with administrator sidebar panel and separate unlock password.
- Pinned TLS Manager connection, no published network ports, no general shell or Supervisor permissions.
- Dashboard for Music health, release checks, updates and lifecycle operations.
- Forms for profile names, PINs, volume caps, extra speakers, quiet hours, parent override and curated media sources.
- Read-only alarm overview when Manager 0.1.3 is installed.
