#!/usr/bin/env python3
"""PaperPanel Music 0.3.1 — dependency-free LAN music controller."""
import argparse
import getpass
import hashlib
import hmac
import secrets
import ipaddress
import json
import math
from datetime import datetime, timezone
import os
from pathlib import Path
import re
import threading
import tempfile
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from http.cookies import SimpleCookie
from urllib.parse import urlparse, urlencode, parse_qs
from urllib.request import Request, build_opener, HTTPRedirectHandler, urlopen
from urllib.error import HTTPError
from media_library import Catalog
from spotify_api import SpotifyFailure, login, uri

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "config.json"
HA_TOKEN = ROOT / ".ha-token"
VERSION = "0.3.1"
PLAYLIST_ID = re.compile(r"^[A-Za-z0-9]{22}$")
PROFILE_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
ENTITY = re.compile(r"^media_player\.[a-z0-9_]+$")

class Failure(Exception):
    pass

class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None

OPENER = build_opener(NoRedirect())
IMAGE_TYPES = {"image/jpeg": ".jpg", "image/png": ".png", "image/gif": ".gif"}

def load():
    if not CONFIG.exists():
        raise Failure("Maak eerst config.json: cp config.example.json config.json")
    c = json.loads(CONFIG.read_text())
    for key in ("player", "spotify_player"):
        if not ENTITY.fullmatch(c[key]):
            raise Failure("Ongeldige media_player-entiteit: " + key)
    url = urlparse(c["ha_url"])
    if url.scheme not in ("http", "https") or not url.netloc or url.username or url.password or url.path not in ("", "/") or url.query or url.fragment:
        raise Failure("ha_url moet de basis-URL van HA zijn.")
    if not str(c.get("spotify_source", "")).strip():
        raise Failure("spotify_source ontbreekt.")
    if not 2 <= int(c["poll_seconds"]) <= 60:
        raise Failure("poll_seconds moet 2–60 zijn.")
    c.setdefault("status_poll_seconds", 1.5)
    c.setdefault("auto_playlists", True)
    c.setdefault("allow_explicit", False)
    if not 0.75 <= float(c["status_poll_seconds"]) <= 60:
        raise Failure("status_poll_seconds moet 0.75–60 zijn.")
    c.setdefault("theme", "light")
    c.setdefault("max_volume", 1.0)
    if c["theme"] not in ("light", "dark") or not 0 <= float(c["max_volume"]) <= 1:
        raise Failure("theme: light/dark; max_volume: 0–1.")
    seen = set()
    for p in c["playlists"]:
        if not PLAYLIST_ID.fullmatch(p["id"]) or p["id"] in seen or not isinstance(p["title"], str):
            raise Failure("Ongeldige of dubbele playlist.")
        seen.add(p["id"])
    profile_configs(c)
    return c

def profile_configs(c):
    """Keep the original profile and its token; additional profiles are isolated."""
    default = dict(c, profile_id="default", profile_name=c.get("default_profile_name", "Family"), pin_hash=c.get("default_pin_hash"), extra_speakers=c.get("default_speakers", []))
    profiles = {"default": default}
    extra = c.get("profiles", [])
    if not isinstance(extra, list):
        raise Failure("profiles moet een lijst zijn.")
    names = {str(default["profile_name"]).casefold()}
    entities = {c["spotify_player"]}
    for raw in extra:
        if not isinstance(raw, dict):
            raise Failure("Ongeldig profiel.")
        key = raw.get("id", "")
        name = raw.get("name", "")
        entity = raw.get("spotify_player", "")
        player = raw.get("player", c["player"])
        source = raw.get("spotify_source", c["spotify_source"])
        if not isinstance(key, str) or not PROFILE_ID.fullmatch(key) or key in profiles:
            raise Failure("Ongeldige of dubbele profiel-ID.")
        if not isinstance(name, str) or not name.strip() or len(name) > 40 or name.casefold() in names:
            raise Failure("Ongeldige of dubbele profielnaam.")
        if not isinstance(entity, str) or not ENTITY.fullmatch(entity) or entity in entities:
            raise Failure("Elk profiel vereist een eigen Spotify media_player-entiteit.")
        if not isinstance(player, str) or not ENTITY.fullmatch(player) or not isinstance(source, str) or not source.strip():
            raise Failure("Ongeldige speaker of Spotify-uitgang voor profiel " + key)
        pc = dict(c, profile_id=key, profile_name=name.strip(), spotify_player=entity,
                  player=player, spotify_source=source, playlists=[], pin_hash=raw.get("pin_hash"), extra_speakers=raw.get("speakers", []))
        profiles[key] = pc
        names.add(name.casefold())
        entities.add(entity)
    for pc in profiles.values():
        outputs(pc)
        pin=pc.get("pin_hash")
        if pin is not None and (not isinstance(pin,str) or not re.fullmatch(r"[a-f0-9]{32}:[a-f0-9]{64}",pin)):
            raise Failure("Ongeldige opgeslagen pincode.")
    return profiles


def outputs(pc):
    result={"default":{"id":"default","name":pc["spotify_source"],"player":pc["player"],"spotify_source":pc["spotify_source"]}}
    extra=pc.get("extra_speakers",[])
    if not isinstance(extra,list):
        raise Failure("speakers moet een lijst zijn.")
    for raw in extra:
        if not isinstance(raw,dict): raise Failure("Ongeldige speaker.")
        key=raw.get("id","")
        name=raw.get("name","")
        player=raw.get("player","")
        source=raw.get("spotify_source","")
        if not isinstance(key,str) or not PROFILE_ID.fullmatch(key) or key in result or not isinstance(name,str) or not name.strip() or len(name)>40 or not isinstance(player,str) or not ENTITY.fullmatch(player) or not isinstance(source,str) or not source.strip():
            raise Failure("Ongeldige speaker in profiel " + pc["profile_id"])
        result[key]={"id":key,"name":name,"player":player,"spotify_source":source}
    return result


def make_pin(pin, salt=None):
    if not isinstance(pin,str) or not re.fullmatch(r"[0-9]{4,8}",pin):
        raise Failure("Gebruik een pincode van 4–8 cijfers.")
    salt = salt or secrets.token_hex(16)
    return salt + ":" + hashlib.pbkdf2_hmac("sha256",pin.encode(),bytes.fromhex(salt),250000).hex()


def pin_matches(pin, saved):
    if not saved: return True
    try: return hmac.compare_digest(make_pin(pin,saved.split(":")[0]),saved)
    except (Failure,ValueError): return False


def spotify_token_path(profile):
    if not isinstance(profile,str) or not PROFILE_ID.fullmatch(profile):
        raise Failure("Ongeldige profiel-ID.")
    return ROOT / ("spotify-token.json" if profile == "default" else "spotify-token-" + profile + ".json")


def save(c):
    tmp = CONFIG.with_suffix(".tmp")
    tmp.write_text(json.dumps(c, ensure_ascii=False, indent=2) + "\n")
    tmp.replace(CONFIG)

def playlist_id(value):
    if value.startswith("spotify:playlist:"):
        value = value.split(":")[-1]
    elif value.startswith("https://open.spotify.com/"):
        parts = urlparse(value).path.strip("/").split("/")
        if len(parts) < 2 or parts[-2] != "playlist":
            raise Failure("Dit is geen Spotify-playlistlink.")
        value = parts[-1]
    if not PLAYLIST_ID.fullmatch(value):
        raise Failure("Ongeldige Spotify-playlist-ID.")
    return value

def cache_cover(pid, url):
    parsed = urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in (
        "i.scdn.co", "mosaic.scdn.co", "image-cdn-ak.spotifycdn.com",
        "image-cdn-fa.spotifycdn.com", "image-cdn.spotifycdn.com"
    ):
        raise Failure("Onbekende Spotify-afbeeldingshost; gebruik --cover met een lokaal bestand.")
    with OPENER.open(Request(url, headers={"User-Agent": "PaperPanel/0.1"}), timeout=12) as res:
        ct = res.headers.get_content_type()
        data = res.read(2_000_001)
    if ct not in IMAGE_TYPES or len(data) > 2_000_000:
        raise Failure("Coverformaat niet ondersteund (JPG, PNG, GIF, max 2 MB).")
    folder = ROOT / "covers"
    folder.mkdir(exist_ok=True)
    name = pid + IMAGE_TYPES[ct]
    (folder / name).write_bytes(data)
    return name

def add_playlist(args):
    c = load()
    pid = playlist_id(args.url)
    title, cover = args.title, None
    if not args.cover:
        try:
            url = "https://open.spotify.com/oembed?" + urlencode({"url": "https://open.spotify.com/playlist/" + pid})
            with OPENER.open(Request(url, headers={"User-Agent": "PaperPanel/0.1"}), timeout=12) as res:
                meta = json.loads(res.read(200_000))
            title = title or meta.get("title")
            if meta.get("thumbnail_url"):
                cover = cache_cover(pid, meta["thumbnail_url"])
        except (OSError, ValueError, Failure) as e:
            print("Automatische cover niet beschikbaar:", type(e).__name__)
    else:
        path = Path(args.cover)
        suffix = path.suffix.lower()
        if suffix == ".jpeg":
            suffix = ".jpg"
        if suffix not in IMAGE_TYPES.values() or path.stat().st_size > 2_000_000:
            raise Failure("Gebruik een lokale JPG, PNG of GIF tot 2 MB.")
        folder = ROOT / "covers"
        folder.mkdir(exist_ok=True)
        cover = pid + suffix
        (folder / cover).write_bytes(path.read_bytes())
    existing = next((p for p in c["playlists"] if p["id"] == pid), None)
    if existing:
        existing["title"] = title or existing["title"]
        if cover:
            existing["cover"] = cover
    else:
        c["playlists"].append({"id": pid, "title": title or "Playlist " + str(len(c["playlists"]) + 1), "cover": cover})
    save(c)
    print("Playlist opgeslagen. Herstart PaperPanel om de wijziging te laden.")

class App:
    def __init__(self, cfg, token):
        self.c, self.token = cfg, token
        self.command_lock = threading.Lock()
        self.art_lock = threading.Lock()
        self.art_cache = None
        self.art_path = None
        self.catalog = Catalog(self, spotify_token_path(cfg.get("profile_id", "default")))

    def request(self, path, body=None, raw=False):
        headers = {"Authorization": "Bearer " + self.token}
        data = None
        if body is not None:
            data = json.dumps(body).encode()
            headers["Content-Type"] = "application/json"
        request = Request(self.c["ha_url"].rstrip("/") + path, data=data, headers=headers)
        try:
            with OPENER.open(request, timeout=10) as res:
                if raw:
                    ct = res.headers.get_content_type()
                    data = res.read(3_000_001)
                    if ct not in IMAGE_TYPES or len(data) > 3_000_000:
                        raise Failure("Afbeelding niet beschikbaar.")
                    return ct, data
                return json.loads(res.read(2_000_001))
        except HTTPError as e:
            if e.code == 403:
                raise Failure("Home Assistant: HTTP 403 (toegang geweigerd; controleer IP-ban en rechten).") from None
            if e.code == 401:
                raise Failure("Home Assistant: HTTP 401 (token geweigerd; probeer na controle python3 paperpanel.py ha-login).") from None
            raise Failure("Home Assistant: HTTP " + str(e.code)) from None
        except (OSError, ValueError):
            raise Failure("Home Assistant niet bereikbaar of onverwacht antwoord.") from None

    def state(self, entity):
        return self.request("/api/states/" + entity)

    def call(self, operation, entity, **kwargs):
        return self.request("/api/services/media_player/" + operation, dict(entity_id=entity, **kwargs))

    def sources(self):
        local = self.state(self.c["player"])
        try:
            spotify = self.state(self.c["spotify_player"])
        except Failure:
            spotify = {}
        la = local.get("attributes", {})
        sa = spotify.get("attributes", {})
        if sa.get("source") != self.c["spotify_source"]:
            spotify = {}
        # A known different input must not be overridden by Spotify.
        if str(la.get("source", "")).lower() in ("line in", "line-in", "aux", "optical", "bluetooth", "airplay", "dlna", "usb", "hdmi", "chromecast", "coaxial"):
            spotify = {}
        return local, spotify

    def feature_player(self, local, spotify, feature, attribute=None):
        for state, entity in ((local, self.c["player"]), (spotify, self.c["spotify_player"])):
            a = state.get("attributes", {})
            if int(a.get("supported_features") or 0) & feature and (attribute is None or a.get(attribute) is not None):
                return entity, a
        return None, {}

    def status(self):
        state, spotify = self.sources()
        a = state.get("attributes", {})
        sp = spotify.get("attributes", {})
        local_state = state.get("state", "unknown")
        spotify_state = spotify.get("state")
        # Prefer explicit speaker playing/paused. Spotify fills idle/on/unknown
        # only when its output is confirmed to be this room.
        if local_state in ("playing", "paused", "buffering") or spotify_state not in ("playing", "paused"):
            merged_state = local_state
        else:
            merged_state = spotify_state
        # Prefer local track metadata unless Spotify is the status fallback and has its own title.
        m = a if a.get("media_title") else sp
        picture = m.get("entity_picture")
        if not picture and m.get("media_title") == a.get("media_title"):
            picture = a.get("entity_picture")
        if not picture and m.get("media_title") == sp.get("media_title"):
            picture = sp.get("entity_picture")
        if isinstance(picture, str) and picture.startswith("/api/media_player_proxy/"):
            version = hashlib.sha256((picture + "|" + str(m.get("media_title")) + "|" + str(m.get("media_artist"))).encode()).hexdigest()[:16]
            with self.art_lock:
                if self.art_path != (picture, version):
                    self.art_cache = None
                    self.art_path = (picture, version)
            art = "/art?v=" + version
        else:
            art = None
        def number(value):
            if isinstance(value, (int, float)) and math.isfinite(value):
                return value
            return None
        duration = number(m.get("media_duration"))
        position = number(m.get("media_position"))
        if position is None and m.get("media_title") == sp.get("media_title"):
            position = number(sp.get("media_position"))
            duration = duration or number(sp.get("media_duration"))
            timing = sp
        else:
            timing = m
        if position is not None and merged_state == "playing" and timing.get("media_position_updated_at"):
            try:
                dt = datetime.fromisoformat(timing["media_position_updated_at"].replace("Z", "+00:00"))
                position += max(0, (datetime.now(timezone.utc) - dt).total_seconds())
            except (ValueError, TypeError):
                pass
        if position is not None:
            position = max(0, min(position, duration)) if duration else max(0, position)
        shuffle_entity, sh = self.feature_player(state, spotify, 32768, "shuffle")
        repeat_entity, rp = self.feature_player(state, spotify, 262144, "repeat")
        seek_entity, _ = self.feature_player(state, spotify, 2, "media_position")
        volume_entity, _ = self.feature_player(state, {}, 4, "volume_level")
        track = uri(sp.get("media_content_id")) if sp and (not a.get("media_title") or a.get("media_title")==sp.get("media_title")) else None
        if track and not track.startswith("spotify:track:"):
            track=None
        return {"track_uri":track,"state": merged_state, "title": m.get("media_title") or a.get("media_title") or "", "artist": m.get("media_artist") or a.get("media_artist") or "", "art": art,
                "position": position, "duration": duration,
                "shuffle": sh.get("shuffle"), "repeat": rp.get("repeat"),
                "volume": number(a.get("volume_level")), "max_volume": float(self.c.get("max_volume", 1.0)),
                "can_shuffle": bool(shuffle_entity), "can_repeat": bool(repeat_entity),
                "can_seek": bool(seek_entity and duration and position is not None),
                "can_volume": bool(volume_entity), "local_state": local_state, "spotify_state": spotify_state}

    def art(self):
        with self.art_lock:
            if not self.art_path:
                raise Failure("Geen albumhoes.")
            if not self.art_cache:
                self.art_cache = self.request(self.art_path[0], raw=True)
            return self.art_cache

    def command(self, cmd, playlist=None, value=None, target=None):
        with self.command_lock:
            if cmd in ("play", "pause", "previous", "next"):
                service = {"play": "media_play", "pause": "media_pause", "previous": "media_previous_track", "next": "media_next_track"}[cmd]
                local, spotify = self.sources()
                entity = self.c["spotify_player"] if local.get("state") not in ("playing", "paused", "buffering") and spotify.get("state") in ("playing", "paused") else self.c["player"]
                self.call(service, entity)
                return
            if cmd in ("shuffle", "repeat", "seek", "volume"):
                local, spotify = self.sources()
                if cmd == "shuffle":
                    entity, a = self.feature_player(local, spotify, 32768, "shuffle")
                    if not entity: raise Failure("Shuffle niet beschikbaar.")
                    self.call("shuffle_set", entity, shuffle=not bool(a["shuffle"]))
                elif cmd == "repeat":
                    entity, a = self.feature_player(local, spotify, 262144, "repeat")
                    if not entity: raise Failure("Herhalen niet beschikbaar.")
                    mode = {"off":"all", "all":"one", "one":"off"}.get(a["repeat"], "off")
                    self.call("repeat_set", entity, repeat=mode)
                elif cmd == "volume":
                    entity, _ = self.feature_player(local, {}, 4, "volume_level")
                    if not entity or type(value) not in (int, float) or not math.isfinite(value) or not 0 <= value <= 1:
                        raise Failure("Volume niet beschikbaar of ongeldig.")
                    self.call("volume_set", entity, volume_level=min(value, float(self.c.get("max_volume", 1.0))))
                elif cmd == "seek":
                    entity, a = self.feature_player(local, spotify, 2, "media_position")
                    duration = a.get("media_duration")
                    if not entity or type(value) not in (int, float) or not math.isfinite(value) or not isinstance(duration, (int, float)) or not 0 <= value <= duration:
                        raise Failure("Spoelen niet beschikbaar of ongeldige positie.")
                    self.call("media_seek", entity, seek_position=value)
                return
            if cmd == "playlist" and any(p["id"] == playlist for p in self.c["playlists"]):
                target = "spotify:playlist:" + playlist
            elif cmd != "media" or not uri(target) or not self.catalog.is_playable(target):
                raise Failure("Onbekende actie of media-item.")
            entity = self.c["spotify_player"]
            source = self.c["spotify_source"]
            a = self.state(entity).get("attributes", {})
            if a.get("source") != source:
                if source not in (a.get("source_list") or []):
                    raise Failure("Speaker niet beschikbaar in dit Spotify-account. Open Spotify Connect met dit account en maak de speaker actief.")
                self.call("select_source", entity, source=source)
                # Refuse to play into an unconfirmed room.
                for _ in range(10):
                    time.sleep(0.7)
                    if self.state(entity).get("attributes", {}).get("source") == source:
                        break
                else:
                    raise Failure("Spotify-uitgang nog niet bevestigd. Probeer opnieuw zodra de gekozen speaker actief is.")
            self.call("play_media", entity, media_content_type=target.split(":")[1], media_content_id=target)

    def public_config(self):
        result = []
        for p in self.c["playlists"]:
            item = {"id": p["id"], "title": p["title"], "cover": None}
            if p.get("cover") and re.fullmatch(re.escape(p["id"]) + r"\.(jpg|png|gif)", p["cover"]) and (ROOT / "covers" / p["cover"]).is_file():
                item["cover"] = "/covers/" + p["cover"]
            result.append(item)
        return {"version": VERSION, "profile_id":self.c.get("profile_id","default"), "profile_name":self.c.get("profile_name","Family"), "speaker_id":self.c.get("speaker_id","default"), "poll_seconds": float(self.c.get("status_poll_seconds", 1.5)), "spotify_linked": self.catalog.spotify.linked, "theme": self.c.get("theme", "light"), "playlists": result}

class Handler(BaseHTTPRequestHandler):
    def allowed_host(self):
        try:
            host = urlparse("//" + self.headers.get("Host", "")).hostname
            if host in ("localhost", *self.server.app.c.get("allowed_hosts", [])):
                return True
            return bool(ipaddress.ip_address(host))
        except (ValueError, TypeError):
            return False

    def output(self, data, kind, status=200, cache=False):
        self.send_response(status)
        self.send_header("Content-Type", kind)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "private, max-age=300" if cache else "no-store")
        if not cache:
            self.send_header("Pragma", "no-cache")
            self.send_header("Expires", "0")
        self.send_header("X-Content-Type-Options", "nosniff")
        if getattr(self,"response_cookie",None): self.send_header("Set-Cookie",self.response_cookie)
        self.end_headers()
        self.wfile.write(data)

    def js(self, data, status=200):
        self.output(json.dumps(data, ensure_ascii=True).encode(), "application/json; charset=utf-8", status)

    def profile_apps(self):
        return getattr(self.server, "apps", {"default":self.server.app})

    def cookie_token(self):
        try:
            c=SimpleCookie()
            c.load(self.headers.get("Cookie",""))
            return c["pp_session"].value if "pp_session" in c else ""
        except Exception:
            return ""

    def selected_app(self, query, require_auth=True):
        profile = query.get("profile", ["default"])
        if len(profile) != 1 or profile[0] not in self.profile_apps():
            raise Failure("Onbekend profiel. Kies opnieuw.")
        pid=profile[0]
        base=self.profile_apps()[pid]
        if require_auth and base.c.get("pin_hash"):
            with self.server.session_lock:
                session=self.server.sessions.get(self.cookie_token())
                if not session or session[0]!=pid or session[1]<time.monotonic():
                    raise Failure("Pincode vereist. Kies dit profiel opnieuw.")
        out=query.get("speaker",["default"])
        choices=getattr(self.server,"outputs",{}).get(pid,{"default":base})
        if len(out)!=1 or out[0] not in choices:
            raise Failure("Deze speaker is niet toegestaan voor dit profiel.")
        return choices[out[0]]

    def unlock(self,data):
        pid=data.get("profile")
        if not isinstance(pid,str) or pid not in self.profile_apps():
            raise Failure("Onbekend profiel.")
        app=self.profile_apps()[pid]
        now=time.monotonic()
        client=(self.client_address[0],pid)
        with self.server.session_lock:
            count, until=self.server.pin_attempts.get(client,(0,0))
            if until<now: count=0
            if count>=5: raise Failure("Te veel pogingen. Wacht 60 seconden.")
            if len(self.server.pin_attempts)>512: self.server.pin_attempts={k:v for k,v in self.server.pin_attempts.items() if v[1]>now}
            if len(self.server.pin_attempts)>1024: raise Failure("Te veel pogingen.")
            self.server.pin_attempts[client]=(count+1,now+60)
        if not pin_matches(data.get("pin",""),app.c.get("pin_hash")):
            raise Failure("Onjuiste pincode.")
        sid=secrets.token_urlsafe(32)
        with self.server.session_lock:
            self.server.pin_attempts.pop(client,None)
            self.server.sessions.pop(self.cookie_token(),None)
            self.server.sessions={k:v for k,v in self.server.sessions.items() if v[1]>now}
            if len(self.server.sessions)>=256: self.server.sessions.pop(next(iter(self.server.sessions)))
            self.server.sessions[sid]=(pid,now+7200)
        self.response_cookie="pp_session="+sid+"; Path=/; HttpOnly; SameSite=Strict"
        self.js({"ok":True})

    def do_GET(self):
        if not self.allowed_host():
            self.send_error(403)
            return
        parsed = urlparse(self.path)
        path = parsed.path
        query = parse_qs(parsed.query)
        try:
            if path == "/api/profiles":
                self.js({"profiles":[{"id":k,"name":a.c.get("profile_name","Family"),"spotify_linked":a.catalog.spotify.linked,"pin":bool(a.c.get("pin_hash"))}
                                     for k,a in self.profile_apps().items()],
                         "theme":self.server.app.c.get("theme","light")})
                return
            if path == "/":
                self.output((ROOT / "index.html").read_bytes(), "text/html; charset=utf-8")
                return
            app = self.selected_app(query)
            if path == "/api/config":
                data=app.public_config()
                base=self.profile_apps()[app.c.get("profile_id","default")]
                data["speakers"]=[{"id":k,"name":v["name"]} for k,v in outputs(dict(base.c,profile_id=base.c.get("profile_id","default"))).items()]
                self.js(data)
            elif path == "/api/status":
                self.js(app.status())
            elif path == "/api/library":
                self.js(app.catalog.library(query.get("category",["playlists"])[0],query.get("refresh",["0"])[0]=="1"))
            elif path == "/api/search":
                self.js(app.catalog.search(query.get("q",[""])[0],query.get("kind",["track"])[0],int(query.get("offset",["0"])[0])))
            elif path == "/api/favorite":
                target=query.get("uri",[""])[0]
                self.js({"favorite": app.catalog.spotify.contains([target]).get(target)})
            elif re.fullmatch(r"/media-cover/[0-9a-f]{24}",path):
                ct, data = app.catalog.get_cover(path.split("/")[-1])
                self.output(data,ct,cache=True)
            elif path == "/art":
                ct, data = app.art()
                self.output(data, ct, cache=True)
            elif re.fullmatch(r"/covers/[A-Za-z0-9]{22}\.(jpg|png|gif)", path):
                name = path.split("/")[-1]
                if not any(p.get("cover") == name for p in app.c["playlists"]):
                    self.send_error(404)
                    return
                ct = {v: k for k, v in IMAGE_TYPES.items()}[Path(name).suffix]
                self.output((ROOT / "covers" / name).read_bytes(), ct, cache=True)
            else:
                self.send_error(404)
        except (Failure, SpotifyFailure, ValueError) as e:
            self.js({"error": str(e)}, 503)
        except OSError:
            self.send_error(404)

    def do_POST(self):
        if not self.allowed_host() or self.headers.get("X-PaperPanel") != "1":
            self.send_error(403)
            return
        parsed = urlparse(self.path)
        if parsed.path not in ("/api/command", "/api/favorite", "/api/unlock", "/api/lock"):
            self.send_error(404)
            return
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if not 1 <= n <= 2048:
                raise ValueError()
            data = json.loads(self.rfile.read(n))
            if not isinstance(data, dict):
                raise ValueError()
            if parsed.path == "/api/unlock":
                self.unlock(data)
                return
            if parsed.path == "/api/lock":
                with self.server.session_lock:
                    self.server.sessions.pop(self.cookie_token(),None)
                self.response_cookie="pp_session=; Path=/; HttpOnly; SameSite=Strict; Max-Age=0"
                self.js({"ok":True})
                return
            app=self.selected_app(parse_qs(parsed.query))
            if parsed.path == "/api/favorite":
                self.js({"favorite":app.catalog.favorite(data.get("uri"), data.get("save"))})
            else:
                app.command(data.get("command"), data.get("playlist"), data.get("value"), data.get("uri"))
                self.js({"ok": True})
        except (ValueError, TypeError, KeyError):
            self.js({"error": "Ongeldige opdracht."}, 400)
        except (Failure, SpotifyFailure) as e:
            self.js({"error": str(e)}, 409)

def save_ha_token(token):
    # NamedTemporaryFile is created with mode 0600; replace only after verification.
    name = None
    try:
        with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=HA_TOKEN.parent,
                                         prefix=".ha-token-", delete=False) as temp:
            name = temp.name
            os.fchmod(temp.fileno(), 0o600)
            temp.write(token.strip() + "\n")
        os.replace(name, HA_TOKEN)
    finally:
        if name is not None and os.path.exists(name):
            os.unlink(name)


def verified_app(c, force_login=False):
    # Environment-provided secrets remain process-local and are never saved.
    env_token = os.environ.get("PAPERPANEL_HA_TOKEN", "").strip()
    persist = False
    if force_login:
        token = getpass.getpass("HA long-lived access token: ").strip()
        persist = True
    elif env_token:
        token = env_token
    elif HA_TOKEN.exists():
        if HA_TOKEN.is_symlink() or not HA_TOKEN.is_file():
            raise Failure("Ongeldig HA-tokenbestand; controleer .ha-token.")
        HA_TOKEN.chmod(0o600)
        token = HA_TOKEN.read_text(encoding="utf-8").strip()
    else:
        token = getpass.getpass("HA long-lived access token: ").strip()
        persist = True
    if not token:
        raise Failure("Geen HA-token opgegeven.")
    app = App(c, token)
    for key in ("player", "spotify_player"):
        print(c[key], ":", app.state(c[key]).get("state"))
    if persist:
        save_ha_token(token)
        print("HA-token veilig opgeslagen.")
    return app


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action")
    add = sub.add_parser("add-playlist")
    add.add_argument("url")
    add.add_argument("title", nargs="?")
    add.add_argument("--cover")
    sl = sub.add_parser("spotify-login")
    sl.add_argument("--profile", default="default")
    add_profile = sub.add_parser("profile-add", help="Voeg een Spotify-profiel toe")
    add_profile.add_argument("id")
    add_profile.add_argument("name")
    add_profile.add_argument("spotify_player")
    add_profile.add_argument("--player")
    add_profile.add_argument("--source")
    output = sub.add_parser("profile-speaker-add", help="Sta een extra speaker voor een profiel toe")
    output.add_argument("profile")
    output.add_argument("id")
    output.add_argument("name")
    output.add_argument("player")
    output.add_argument("source")
    pin = sub.add_parser("profile-pin", help="Stel optionele pincode in")
    pin.add_argument("profile")
    pin.add_argument("--remove",action="store_true")
    sub.add_parser("ha-login", help="Vervang het lokaal bewaarde HA-token")
    args = parser.parse_args()
    try:
        if args.action == "spotify-login":
            profiles = profile_configs(load())
            if args.profile not in profiles:
                raise Failure("Onbekend profiel. Voeg het eerst toe met profile-add.")
            print("Koppel Spotify-profiel:", profiles[args.profile]["profile_name"])
            login(spotify_token_path(args.profile),input("Spotify Client ID: "))
            return
        if args.action == "add-playlist":
            add_playlist(args)
            return
        c = load()
        if args.action == "profile-add":
            raw = {"id":args.id,"name":args.name,"spotify_player":args.spotify_player}
            if args.player: raw["player"] = args.player
            if args.source: raw["spotify_source"] = args.source
            c.setdefault("profiles", []).append(raw)
            profile_configs(c)
            save(c)
            print("Profiel toegevoegd. Koppel het met spotify-login --profile " + args.id)
            return
        profiles = profile_configs(c)
        if args.action in ("profile-speaker-add","profile-pin"):
            if args.profile not in profiles: raise Failure("Onbekend profiel.")
            raw = c if args.profile=="default" else next(x for x in c["profiles"] if x["id"]==args.profile)
            if args.action=="profile-speaker-add":
                key="default_speakers" if raw is c else "speakers"
                raw.setdefault(key,[]).append({"id":args.id,"name":args.name,"player":args.player,"spotify_source":args.source})
            else:
                key="default_pin_hash" if raw is c else "pin_hash"
                if args.remove: raw.pop(key,None)
                else:
                    value=getpass.getpass("Nieuwe pincode (4–8 cijfers): ")
                    if value!=getpass.getpass("Herhaal pincode: "): raise Failure("Pincodes komen niet overeen.")
                    raw[key]=make_pin(value)
            profile_configs(c)
            save(c)
            print("Opgeslagen. Herstart PaperPanel.")
            return
        app = verified_app(profiles["default"], force_login=args.action == "ha-login")
        if args.action == "ha-login":
            return
        server = ThreadingHTTPServer((c["host"], int(c["port"])), Handler)
        server.app = app
        server.apps = {"default":app}
        for key, pc in profiles.items():
            if key != "default":
                other = App(pc, app.token)
                other.command_lock = app.command_lock
                server.apps[key] = other
                print("Profiel:", pc["profile_name"], "| Spotify:", "gekoppeld" if other.catalog.spotify.linked else "nog koppelen")
        server.outputs={}
        server.sessions={}
        server.pin_attempts={}
        server.session_lock=threading.Lock()
        for key, base in server.apps.items():
            server.outputs[key]={"default":base}
            for oid, speaker in outputs(base.c).items():
                if oid=="default": continue
                pc=dict(base.c,player=speaker["player"],spotify_source=speaker["spotify_source"],speaker_id=oid)
                other=App(pc,app.token)
                other.command_lock=app.command_lock
                other.catalog=base.catalog
                server.outputs[key][oid]=other
        print("PaperPanel Music " + VERSION + " op poort " + str(c["port"]), flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            server.server_close()
    except (Failure, SpotifyFailure, OSError, KeyError, ValueError) as e:
        parser.exit(1, str(e) + "\n")

if __name__ == "__main__":
    main()
