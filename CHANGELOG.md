# Changelog

## Music 0.3.7 / HA OS app 0.1.2
- Herstel van een gewijzigde HA Spotify-entiteit vanuit Admin: actuele HA-selectie, expliciete bevestiging van hetzelfde account, controle op dubbele koppelingen en verouderde instellingen. Bestaande profielen, tokens, speakers en wekkers blijven behouden. Handmatige Music-herstart; Manager 0.1.4 volstaat.

## Music 0.3.6
- Een ontbrekende HA-entiteit (HTTP 404, bijvoorbeeld na het hernoemen van een Spotify-account) verhindert niet meer dat andere profielen starten met een bestaande HA-koppeling. Log en foutmelding noemen de exacte entiteit; geen automatische accountwissel, wijzigingen aan tokens of wekkers. Authenticatiefouten blijven blokkerend.

## Music 0.3.5
- Bij handmatig starten van Spotify-media: ondersteunde power-on voor een slapende fysieke speaker, maximaal drie gerichte Spotify Connect-herdetecties en bevestiging van de gekozen uitgang. Geen proefmuziek of fallback naar andere kamers. Stille uren blijven gecontroleerd; wekkerlogica ongewijzigd.

## Music 0.3.4 / Manager 0.1.4 / HA OS app 0.1.1
- Profiel- en speaker-ID automatisch gegenereerd; bestaande ID’s blijven intact.
- HA-entiteiten en Spotify Connect-bronlijst automatisch in Admin; handmatige fallback.
- Spotify Web API koppelen vanuit Admin via PKCE, terugkeer-URL plakken, accountnaam ophalen en bevestigen. Music moet gestopt zijn bij definitief opslaan; start uitsluitend handmatig.
- Zoek radio-playlists vanuit een nummer in lijst- en tegelweergave en bewaar met hartje. Geen echte Spotify Track Radio: de aanbevelingen-API is niet beschikbaar voor nieuwe apps.

## HA OS app 0.1.0 / Manager 0.1.3
- Zelfstandige HA-beheerapp in de zijbalk met afzonderlijk beheerderswachtwoord en TLS-pinning.
- Overzicht, Music-updates en servicebediening, profielen/speakers, stille uren en mediabronnen.
- Manager 0.1.3 biedt een alleen-lezen wekkerlijst via de beveiligde API; geen wijziging aan Music 0.3.3 of de wekkeropslag.
- Geen algemene SSH-, HA- of Supervisor-rechten. Manager-upgrade blijft lokaal; wekkers bewerken en Spotify OAuth blijven in hun bestaande interfaces.

## Music 0.3.3 / Manager & HA 0.1.2
- Eenmalige datumwekker of herhaling per weekdag; verlopen/gemiste eenmalige wekkers gaan uit, ook bij herstart. Bestaande weekdagwekkers blijven herhaald.
- Bibliotheek “Meer”: beheer geselecteerde Radio Browser-zenders, WiiM/TuneIn-presets, lokale audio en geselecteerde Music Assistant/Navidrome-playlists per profiel en fysieke speaker.
- Radio/preset/lokale audio als proefwekkerbron met nulvolume-, afspeelstatus- en broncontrole; MA alleen handmatig (nog geen alarm). Offline generator voor regen, oceaan en bos.
- HA-opties: profielen toevoegen, naam/PIN/volumelimiet wijzigen, extra speakers toevoegen/verwijderen en bronnen beheren. Na profielwijziging Music handmatig herstarten. Spotify Web API OAuth blijft lokaal.
- Geen automatisch afspelen bij installatie. Manager en HACS-integratie moeten eenmalig afzonderlijk worden bijgewerkt.

## Music 0.3.2 / Manager & HA 0.1.1 (alarm preview)
- Wekker per profiel en fysieke speaker met meerdere weekdagen, volumeopbouw, duur, snooze en standaardplaylist.
- Conflictmelding en voorrang voor eerste opbouw/snooze; gecontroleerde overdracht daarna.
- Instelbare stille uren, opt-in speakerbescherming en ouder-override (standaard uit; pincode vereist), via HA-opties.
- Nulvolume en bevestigde Spotify-uitgang vóór start; geen inhaalwekkers na herstart.
- Radio Browser, TuneIn-presets en lokale ambientgeluiden volgen als afzonderlijke mediabronnen.

## Manager / HA integration 0.1.0 (preview)
- Aparte TLS-beheeragent met HA-bron-IP-beperking en eigen token.
- HACS-integratie met servicestatus, versie, start/stop/herstart en Music-update-entiteit.
- Gecontroleerde stabiele release-download, codebackup en automatisch herstel bij mislukte start.
- Music blijft op 0.3.1; profielenbeheer en Manager-updates volgen later.

## 0.3.1
- Gevulde en omlijnde grafische hartjes in lijst, tegels en speler, zonder lettertypeafhankelijkheid.
- Kleinere favorietknop in lijst voor meer ruimte voor titels.

## 0.3.0
- Tegel-/lijstweergave en A-Z, Z-A, favorieten eerst of originele volgorde; voorkeur per profiel en categorie.
- Profielkeuze bij eerste start, laatst gebruikte profiel onthouden, wisselknop.
- Afzonderlijke HA Spotify-entiteit en OAuth-token per profiel; server-side toegestane speakers en optionele gehashte PIN.
- Gebruikersservice voor automatisch starten; links/rechts en PageUp/PageDown indien ontvangen door browser.
- HA-beheerinterface en Music Assistant/Navidrome blijven volgende stappen.

## 0.2.3
- Zon/maan vervangen door grafische CSS-iconen zonder afhankelijkheid van Unicode-lettertypen.
- Standaard volumebereik 0–100%; een aangepaste max_volume in config.json blijft gerespecteerd.

## 0.2.2
- Cache-busting voor alle GET-API-verzoeken, plus verse configuratie bij bibliotheek/zoeken.
- Zoekscherm is toegankelijk ongeacht eerder gecachte koppelingsstatus; de server valideert zoekopdrachten.
- Statuspolling start ook wanneer de initiële configuratieaanvraag faalt.

## 0.2.1
- Permanente HA-tokenopslag (0600), pas na succesvolle validatie, met expliciete ha-login voor vervanging.
- Duidelijkere 401/403-foutmeldingen.
- Spotify-accountbevestiging accepteert Enter.

## 0.2.0
- Snellere statuspolling (1,5 seconde).
- HA Spotify-mediabibliotheek: automatische import van playlists, gevolgde artiesten, opgeslagen nummers en albums.
- Optionele eigen Spotify Web API-koppeling (PKCE) voor zoeken en echte Spotify-favorieten.
- Favorietknop per item en bij het actuele Spotify-nummer indien herkenbaar.
- Zon/maan-themaschakelaar met lokale voorkeur.
- Paginering met 2 of 4 items per pagina afhankelijk van schermhoogte.

## 0.1.1
- Compacte, viewport-afhankelijke interface met vier playlisttegels per pagina.
- Scroll-/zoomlock; eenmalige poging om de adresbalk van oude WebKit te verbergen.
- Licht/donker instelbaar, lichte modus standaard.
- Statusfallback van Spotify bij onzekere/idle speakerstate, alleen bij juiste actieve Spotify-uitgang.
- Cache-busting statuspolls en korte snelle polling na acties.
- Voortgang en duur, tikken om te spoelen indien ondersteund.
- Shuffle, repeat, volumebalk en +/- (configureerbare standaardlimiet 60%).
- Uitgebreide backendtests voor statusfallback, functietoewijzing en volumelimiet.

## 0.1.0
- Eerste Sony-compatibele afspeelscherm, cover, playlistselectie, vaste HA-entiteiten, server-side token.
