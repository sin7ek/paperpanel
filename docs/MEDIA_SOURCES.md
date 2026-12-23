# Curated media sources (preview)

With Music 0.3.3, HA integration 0.1.2, open **Settings > Devices & services >
PaperPanel > Configure > Add media source**. Only the chosen profiles and
physical speakers see the source under Bibliotheek > Meer. Use a unique
lowercase ID, e.g. rain or radio1. No arbitrary URL entry is exposed to the child
interface. Spotify remains the normal library/search/favorites provider.

Always **test manually during the day** on each actual speaker. HA media player
support varies. No new sources are added automatically and no test plays audio.

| Kind | Content ID | Wekker |
| --- | --- | --- |
| Radio Browser | `media-source://radio_browser/<station UUID>` | Experimental |
| WiiM/Audio Pro preset | Preset number, e.g. `1` | Experimental |
| Local HA media | `media-source://media_source/local/paperpanel/rain.wav` | Experimental |
| Music Assistant / Navidrome | `media_player.<MA entity>\|<provider>://playlist/<id>` | Manual only |

For Radio Browser, select a station with the HA Play media action editor, view
YAML and copy the media_content_id. For TuneIn, save the station as a preset
using the speaker app, and use the preset number. Direct TuneIn API browsing is
not implemented. For local media select the audio file in the Media browser;
HA serves the actual audio, not the old reader. Supported local filename
extensions: wav, mp3, flac, ogg, m4a, aac; the speaker must support the format.

MA: install/configure the Music Assistant integration and its applicable provider,
including Navidrome/Subsonic if desired. Copy the actual playlist provider URI
from MA, and prefix it with the MA media_player entity ID and a literal pipe.
Select exactly one corresponding physical speaker. The administrator must
verify that mapping; the app refuses grouped or unavailable MA entities.
There is no general MA library browse/search yet. MA alarms stay disabled until
safe output routing has been verified.

## Original ambient audio (no external recordings)

On the NUC, update the source clone and run one of these commands. This creates a
file, it does not play audio. Choose a duration long enough for the alarm (30 min
default, up to 180). The samples are procedurally generated and require no
subscription or download.
```bash
cd ~/paperpanel-source
python3 tools/generate_ambient.py rain ~/rain.wav --minutes 30
python3 tools/generate_ambient.py ocean ~/ocean.wav --minutes 30
python3 tools/generate_ambient.py forest ~/forest.wav --minutes 30
```
Copy the WAV files to the HA local media directory under paperpanel/ (using your
existing HA Media upload/file-access method). Add each as a Local HA media source.
Each 30-minute WAV is about 58 MB. Files are not included in the update ZIP.
Synthetic soundscapes are not real nature recordings; listen before using as an alarm.

## Alarm guardrails

An extra source can be selected as a default or specific alarm (except MA).
The scheduler checks quiet hours, confirms physical volume zero before and
after starting, and ramps only when the physical player reports playing with
a stable media_content_id. If the device does not report that metadata, the
alarm stays muted briefly and stops rather than raising volume blindly. A
changed source or manual volume change stops the ramp. No restart catch-up.
These are best-effort safeguards; device-side volume restoration and
unreported external activity cannot be completely controlled by HA.
For especially important quiet hours, enable explicit protection on the physical
speaker in HA. The direct-source profile ownership tracked by Music lives in RAM;
speaker protection also applies after a Music restart.
