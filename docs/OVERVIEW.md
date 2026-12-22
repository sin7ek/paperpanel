# PaperPanel

PaperPanel repurposes an old e-reader as a simple, touch-friendly E Ink controller. The device only displays a lightweight local web page; the Linux host communicates with Home Assistant and Spotify.

## Music v0.3.1

- Playback controls, album artwork, progress, volume, shuffle and repeat
- Spotify library, search and favorites
- Paginated list and grid views with sorting
- Multiple account profiles and per-profile speaker allowlists
- Optional profile PINs, dark/light themes and remembered preferences
- Legacy-browser-compatible HTML, CSS and JavaScript
- Optional systemd user service

## Installation

Requires Python 3.9+ on a Linux host, Home Assistant with a media player entity and the Spotify integration, and a browser on the e-reader.

1. Copy `config.example.json` to `config.json`.
2. Fill in the local Home Assistant URL and the actual speaker/Spotify media player entity IDs and Spotify Connect source.
3. Run `python3 paperpanel.py` and enter a Home Assistant long-lived access token when prompted. It is saved locally after successful validation.
4. Open `http://PAPERPANEL_HOST:8765/` from the e-reader.
5. For direct Spotify search/favorites, follow the OAuth instructions in the main README.

Do not publish the server directly to the internet. This is a trusted-LAN application. Optional profile PINs are a household convenience, not an internet security boundary. Do not commit any token, local configuration or private cover artwork.

## Development

```sh
python3 -m unittest -q
node test_frontend.js
```

Actual hardware and OAuth flows require manual testing. See the [project status](../PROJECT_STATUS.md) for what is implemented and what remains planned.
