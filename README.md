# PaperPanel Music v0.3.7

**Home Assistant OS:** an optional [PaperPanel Admin app](paperpanel_admin/DOCS.md) is available in this repository. Add the same GitHub repository to the HA App store (not HACS) for the administrator sidebar panel. Music and its scheduler stay on the NUC; the HACS integration remains available for entities and automations.

**New:** dated one-time or recurring alarms, curated extra media sources, and HA-managed profile names, PINs, speaker permissions and volume limits (Manager / integration 0.1.2). See [alarms](docs/SCHEDULES.md), [media sources](docs/MEDIA_SOURCES.md) and [manager setup](docs/SETUP_MANAGER.md).

E Ink music controller for older e-readers, tested on the Sony PRS-T3 family. A small Linux host runs the server; Home Assistant controls the configured speaker and Spotify account.

See [English overview](docs/OVERVIEW.md) and [project status](PROJECT_STATUS.md). The current user interface and detailed setup instructions below are in Dutch. Geen aanvullende Python-pakketten nodig (Python 3.9+).

## Update van v0.1.x of v0.2.x

Stop de server (Ctrl+C), kopieer de zip naar de thuismap van je NUC en pak de zip uit:

```bash
cd ~
python3 -m zipfile -e PaperPanel-Music-v0.3.1.zip .
cd ~/paperpanel-music
python3 paperpanel.py
```

Bestaande config.json en covers worden **niet** overschreven. Gebruik niet opnieuw `cp config.example.json config.json`.
Voor een nieuwe installatie: maak config.json uit config.example.json en stel het HA-adres en de twee media_player-entiteiten in. Voer het HA long-lived access token uitsluitend in de verborgen terminalprompt in. Vanaf v0.2.1 wordt het token na succesvolle controle opgeslagen in het lokale bestand `.ha-token` (modus 0600). Bij volgende starts is geen invoer nodig. ZIP-updates bevatten geen tokenbestanden. Vervang een verlopen of ingetrokken token met `python3 paperpanel.py ha-login` en herstart PaperPanel. Een via PAPERPANEL_HA_TOKEN meegegeven token wordt niet opgeslagen.

Open `http://<LAN-IP-NUC>:8765/` op de Sony. De automatische bibliotheekimport en snellere statuspolling werken zonder extra Spotify-autorisatie.

## Optionele rechtstreekse Spotify Web API (zoeken en echte favorieten)

PaperPanel gebruikt Spotify Authorization Code met PKCE; een Client Secret is niet nodig. Gebruik dezelfde bestaande Spotify Developer-app als voor Home Assistant. Maak geen tweede app aan.

1. Open https://developer.spotify.com/dashboard. Open jouw bestaande app > Settings > Redirect URIs.
2. Voeg **exact** toe: `http://127.0.0.1:8766/callback`. Laat de bestaande HA redirect URI staan. Sla op.
3. Open een nieuw PowerShell-venster op Windows:

```powershell
ssh -L 8766:127.0.0.1:8766 user@PAPERPANEL_HOST
```

4. In deze SSH-sessie:

```bash
cd ~/paperpanel-music
python3 paperpanel.py spotify-login
```

5. Plak de Client ID van de bestaande Spotify-app. Open de getoonde Spotify-autorisatie-URL in je Windows-browser. Meld je aan met het kinderaccount, geef toestemming, controleer de accountnaam in de terminal en druk op Enter als het klopt, of typ n om af te breken. Deze SSH-portforward is alleen tijdens de koppeling nodig. Als de browser een andere account toont, annuleer.
6. Start PaperPanel opnieuw (ook als het zonder Web API al draaide). Het token staat nu uitsluitend op de NUC in spotify-token.json, met bestandsmodus 0600. De browser ontvangt nooit een Spotify- of HA-token.

Koppeling is nodig voor cataloguszoekfunctie en voor opslaan/verwijderen in de Spotify-bibliotheek. Tokenvernieuwing gebeurt automatisch. Om de koppeling te verwijderen: stop PaperPanel, verwijder spotify-token.json en verwijder desgewenst toegangsrechten in het Spotify-account. De app op het Spotify Developer Dashboard hoeft niet verwijderd; HA gebruikt die ook.

## Profielen en speakers

De bestaande Spotify-koppeling blijft behouden als profiel `default`. Bij de eerste start verschijnt de profielkeuze. PaperPanel onthoudt lokaal het laatst gekozen profiel; bij een profiel met PIN verschijnt de PIN-vraag opnieuw. Tik linksboven op de profielnaam om te wisselen. Er wordt niet automatisch muziek gestart bij het kiezen van een profiel.

Voor een tweede Spotify-account: koppel dat account ook als eigen Spotify-entiteit in Home Assistant en controleer de entiteits-ID. Controleer in het Spotify Developer Dashboard of het account toegang heeft tot de app. Voeg bijvoorbeeld Personal toe (de Spotify- en speakerentiteiten en Source hieronder zijn voorbeelden; vervang ze door jouw werkelijke waarden):

```bash
python3 paperpanel.py profile-add personal "Personal" media_player.spotify_personal --player media_player.woonkamer --source "Woonkamer"
python3 paperpanel.py profile-speaker-add personal kinderkamer "Kinderkamer" media_player.kinderkamer "Kinderkamer"
python3 paperpanel.py profile-pin personal
```

Herhaal profile-speaker-add voor andere toegestane speakers. Alleen de geconfigureerde speakers verschijnen voor dit profiel; het standaard kinderprofiel heeft alleen Kinderkamer, tenzij je er zelf een extra speaker aan toevoegt. Gebruik de exacte Spotify Connect-bronnaam zoals die in HA verschijnt. Een speaker moet in het betreffende Spotify-account beschikbaar zijn. Na hernoemen van een HA Spotify-entiteit: open PaperPanel Admin > Profielen > HA Spotify-entiteit wijzigen (Admin 0.1.2 / Music 0.3.7). Bevestig dat het hetzelfde Spotify-account is; herstart Music daarna handmatig. Music logt de ontbrekende entiteit en kan met een bestaande geldige HA-koppeling de overige profielen blijven bedienen; een ontbrekende Spotify-entiteit wordt nooit automatisch door een ander account vervangen.

Koppel daarna het juiste account via de eerder beschreven SSH-portforward en:

```bash
python3 paperpanel.py spotify-login --profile personal
```

Gebruik de Client ID van de bestaande app en controleer de weergegeven Spotify-accountnaam. Start PaperPanel opnieuw. Het nieuwe token `spotify-token-personal.json` wordt apart opgeslagen; het oorspronkelijke token wordt niet vervangen. Volgende profielen krijgen hun eigen ID, HA Spotify-entiteit en tokenbestand.

Pincode wijzigen: `python3 paperpanel.py profile-pin personal`. Verwijderen: `python3 paperpanel.py profile-pin personal --remove`. Herstart telkens na wijzigingen. PIN's worden gehasht opgeslagen, met server-side controle en tijdelijke poginglimiet. Een ontgrendelde sessie verloopt na twee uur of bij profielwissel. Dit is een gezinsbeperking op een vertrouwd LAN, geen sterke netwerkbeveiliging: PaperPanel gebruikt HTTP. Zonder PIN kan iedereen met toegang tot dit LAN een ouderprofiel kiezen.

## Automatisch starten (optioneel)

Voer de eerste keer PaperPanel handmatig uit zodat .ha-token is opgeslagen. Stop daarna de handmatig gestarte server en installeer de bijgeleverde systemd-gebruikersservice:

```bash
mkdir -p ~/.config/systemd/user
cp ~/paperpanel-music/paperpanel-music.service ~/.config/systemd/user/
systemctl --user daemon-reload
systemctl --user enable --now paperpanel-music
sudo loginctl enable-linger "$USER"
```

Na een ZIP-update: `systemctl --user restart paperpanel-music`. Details: `systemctl --user status paperpanel-music`, `journalctl --user -u paperpanel-music -n 50`. Stop een draaiende service met `systemctl --user stop paperpanel-music` voordat je handmatig test.

## Bibliotheek en bediening

- Wissel per categorie tussen tegels en compacte lijst. Sorteer op Spotify-volgorde/relevantie, A-Z, Z-A of favorieten eerst. De bibliotheek sorteert alle opgehaalde items; bij zoeken sorteert Spotify per resultaatblok van maximaal tien resultaten. Voorkeuren worden per profiel, categorie en modus onthouden als localStorage werkt.
- Fysieke links/rechts of PageUp/PageDown toetsen bedienen vorige/volgende nummer of pagina als de Sony-browser ze als toetsenbordgebeurtenis doorgeeft. Niet gegarandeerd op de Sony.
- Bibliotheek haalt playlists, gevolgde artiesten, opgeslagen nummers en albums op via de **specifieke HA Spotify-entiteit**. Handmatig toegevoegde playlists worden samengevoegd (zonder duplicaten). Een lijst blijft maximaal twee minuten gecachet, of tik op vernieuwen.
- Zoek op nummers, artiesten, playlists en albums. Tik op een kaart om af te spelen; het hartje slaat het item op in het daadwerkelijke Spotify-account of verwijdert het. Als Spotify een item niet kan afspelen, is de afspeelknop uitgeschakeld. Bij het huidige nummer staat ook een hart als HA een eenduidige Spotify-track-ID levert.
- Spotify-uitgang moet bevestigd zijn als de gekozen, toegestane speaker. Bij handmatig starten van Spotify-media probeert PaperPanel een slapende speaker te wekken als de fysieke HA-entiteit turn_on ondersteunt en ververst het de Spotify Connect-lijst maximaal drie keer. Als de speaker niet wordt gevonden, wek hem handmatig; PaperPanel speelt niet af op een andere speaker. Wekkers behouden hun eigen strengere veiligheidscontrole.
- Coverdownloads verlopen via de server, alleen vanuit HTTPS Spotify-CDN-hosts. Geen externe HTTPS-verzoeken door de Sony.
- Statuscontrole standaard **1,5 s**; de e-ink-voortgang wijzigt in stappen van 10 seconden. Spotify- en HA-integraties kunnen zelf nog een vertraging hebben. Geen streaming van audio door PaperPanel.
- Zon/maan rechtsboven wisselt thema (CSS-iconen zonder Unicode-lettertype). De voorkeur wordt bewaard als de oude browser localStorage ondersteunt. Licht is standaard.
- Scroll/zoomlock; Sony bepaalt of de native adresbalk verdwijnt. `/?kiosk=manual` geeft acht seconden om eerst handmatig omhoog te vegen.
- Volume +/- en tikbare volumebalk, beperkt door max_volume (standaard 1.0, geen automatische volumewijziging). Dit is een softwarelimiet, geen gekalibreerde geluidssterktelimiet.

## Configuratie-opties (in config.json, optioneel)

```json
"status_poll_seconds": 1.5,
"auto_playlists": true,
"allow_explicit": false,
"max_volume": 1.0,
"theme": "light"
```

Voor een bestaande installatie blijft de ingestelde max_volume behouden. Zet max_volume in config.json expliciet op 1.0 om tot 100% te kunnen regelen. Zet auto_playlists op false als je alleen je eerder handmatig geselecteerde playlists wilt tonen. De zoekfunctie is na autorisatie beschikbaar. Standaard worden expliciet gemarkeerde losse tracks uit zoekresultaten weggelaten; playlists, artiesten en albums kunnen alsnog expliciete tracks bevatten. Het is geen volledige ouderlijke contentfilter; stel de Spotify-accountbeperkingen ook in. Er verschijnen geen podcasts of sociale feeds in PaperPanel.

## Handmatig een playlist toevoegen

```bash
python3 paperpanel.py add-playlist 'SPOTIFY-PLAYLISTLINK' 'Naam op de Sony'
```

Optioneel `--cover '/pad/naar/cover.jpg'` (JPG, PNG, GIF maximaal 2 MB). Herstart de server na configuratiewijzigingen.

## Beveiliging en teststatus

Uitsluitend voor een vertrouwd lokaal netwerk; niet naar internet publiceren. Profielen zonder PIN zijn vrij bereikbaar voor apparaten op het vertrouwde LAN. Profielen met PIN vereisen een geautoriseerde browsersessie; de server controleert altijd de toegestane speakers. Gebruik netwerk/firewallregels indien nodig. Geen tokens in HTML, JSON-responses of browser; nooit config.json, .ha-token, spotify-token*.json of andere inloggegevens in Git publiceren. OAuth via de Admin gebruikt een geregistreerde loopback-redirect, een handmatig teruggeplakte URL, state-controle en een eenmalige PKCE-verifier. De bestaande CLI-koppeling met SSH-tunnel blijft optioneel. Geen raw HA-service- of Spotify API-proxy: de backend staat alleen de geïmplementeerde acties toe.

Backendtests gebruiken gesimuleerde HA/Spotify-responses; verificatie van live Spotify OAuth, de daadwerkelijke HA browse-respons en de lay-out op de Sony volgt bij de installatie.

## Roadmap

- Aparte beheerinterface, bij voorkeur bereikbaar vanuit Home Assistant; profielen, PIN's, Spotify-koppeling en toegestane speakers beheren.
- Navidrome (geselecteerde playlists) en Music Assistant.
- Slaapstand/reconnect en live verificatie van Sony-hardwareknoppen.

## PaperPanel Manager / Home Assistant (preview)

A separate systemd user-service manager and HACS-compatible integration are available.
They provide connection and service diagnostics, start/stop/restart, release checking,
and a native Music update entity with verified downloads and code rollback.
See [Manager installation](docs/SETUP_MANAGER.md) for the one-time setup.
No changes to the legacy e-reader interface are needed.

## Wekkers en stille uren (preview)

Zie [Wekkers en stille uren](docs/SCHEDULES.md) voor de instelbare planning, opt-in speakerbescherming, HA-beheer en veilige wekkeropbouw.
