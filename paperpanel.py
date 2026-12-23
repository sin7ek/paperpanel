#!/usr/bin/env python3
"""PaperPanel Music 0.3.4 — dependency-free LAN music controller."""
import argparse
import getpass
import hashlib
import hmac
import secrets
import ipaddress
import json
import math
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError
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
from spotify_api import SpotifyFailure, login, uri, begin_authorization, complete_authorization

ROOT = Path(__file__).resolve().parent
CONFIG = ROOT / "config.json"
HA_TOKEN = ROOT / ".ha-token"
VERSION = "0.3.7"
PLAYLIST_ID = re.compile(r"^[A-Za-z0-9]{22}$")
PROFILE_ID = re.compile(r"^[a-z0-9][a-z0-9_-]{0,31}$")
ENTITY = re.compile(r"^media_player\.[a-z0-9_]+$")

class Failure(Exception):
    pass

class EntityNotFound(Failure):
    """HA returned 404 for a configured entity, not an auth failure."""
    def __init__(self, entity):
        super().__init__("Home Assistant-entiteit ontbreekt (HTTP 404): " + entity)
        self.entity = entity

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
                  player=player, spotify_source=source, playlists=[], pin_hash=raw.get("pin_hash"), extra_speakers=raw.get("speakers", []), max_volume=raw.get("max_volume", c.get("max_volume", 1)))
        profiles[key] = pc
        names.add(name.casefold())
        entities.add(entity)
    for pc in profiles.values():
        level = pc.get("max_volume", 1)
        if type(level) not in (int, float) or not math.isfinite(level) or not 0 <= level <= 1:
            raise Failure("Profiellimiet moet tussen 0 en 100% liggen.")
        if not isinstance(pc["profile_name"], str) or not pc["profile_name"].strip() or len(pc["profile_name"]) > 40:
            raise Failure("Ongeldige profielnaam.")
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


def admin_profiles(c, action=None):
    """Fixed administrator operations; do not expose credentials or PIN hashes."""
    profiles = profile_configs(c)
    if action is not None:
        if not isinstance(action, dict):
            raise Failure("Ongeldige profielactie.")
        action = dict(action)
        op, pid = action.get("action"), action.get("profile")
        if op == "add_profile" and not pid:
            while True:
                pid = "profile-" + secrets.token_hex(8)
                if pid not in profiles:
                    break
            action["profile"] = pid
        if op == "add_speaker" and "id" not in action:
            action["id"] = "speaker-" + secrets.token_hex(8)
        if not isinstance(pid, str) or not PROFILE_ID.fullmatch(pid):
            raise Failure("Ongeldig profiel.")
        if op == "add_profile":
            if set(action) != {"action", "profile", "name", "spotify_player", "player", "spotify_source", "max_volume", "pin"} or pid in profiles:
                raise Failure("Ongeldig nieuw profiel.")
            raw = {"id": pid, **{k: action[k] for k in ("name", "spotify_player", "player", "spotify_source")}}
            c.setdefault("profiles", []).append(raw)
            raw["max_volume"] = admin_volume(action["max_volume"])
            if action["pin"]:
                raw["pin_hash"] = make_pin(action["pin"])
        else:
            if pid not in profiles:
                raise Failure("Onbekend profiel.")
            raw = c if pid == "default" else next(x for x in c["profiles"] if x["id"] == pid)
            if op == "edit_profile":
                if set(action) != {"action", "profile", "name", "max_volume", "pin", "remove_pin"} or type(action["remove_pin"]) is not bool or not isinstance(action["pin"], str):
                    raise Failure("Ongeldige profielinstellingen.")
                name_key, pin_key = ("default_profile_name", "default_pin_hash") if pid == "default" else ("name", "pin_hash")
                raw[name_key] = action["name"]
                if pid == "default":
                    for extra in c.get("profiles", []):
                        extra.setdefault("max_volume", c.get("max_volume", 1))
                raw["max_volume"] = admin_volume(action["max_volume"])
                if action["pin"] and action["remove_pin"]:
                    raise Failure("Kies nieuwe pincode of verwijderen.")
                if action["pin"]:
                    raw[pin_key] = make_pin(action["pin"])
                elif action["remove_pin"]:
                    raw.pop(pin_key, None)
            elif op == "rebind_spotify":
                # Repair an entity reference, never replace the Spotify identity
                # or move a token. The HA REST state does not prove account
                # identity, so the authenticated admin must confirm it.
                if (set(action) != {"action", "profile", "previous", "spotify_player", "confirm_same_account"}
                        or action["confirm_same_account"] is not True):
                    raise Failure("Bevestig dat dit hetzelfde Spotify-account is.")
                previous, replacement = action["previous"], action["spotify_player"]
                if previous != profiles[pid]["spotify_player"]:
                    raise Failure("De koppeling is intussen gewijzigd. Vernieuw de profielen.")
                if not isinstance(replacement, str) or not ENTITY.fullmatch(replacement) or replacement == previous:
                    raise Failure("Kies een andere geldige Spotify-entiteit.")
                if any(pc["spotify_player"] == replacement for pc in profiles.values()):
                    raise Failure("Deze Spotify-entiteit is al gekoppeld aan een ander profiel.")
                if replacement in {out["player"] for pc in profiles.values() for out in outputs(pc).values()}:
                    raise Failure("Kies een Spotify-account, geen fysieke speaker.")
                # Revalidate against live HA discovery, not a stale UI list.
                candidates = admin_entities(c)["entities"]
                if not any(e["id"] == replacement and e["spotify"] for e in candidates):
                    raise Failure("Spotify-entiteit niet gevonden in Home Assistant.")
                raw["spotify_player"] = replacement
            elif op == "add_speaker":
                if set(action) != {"action", "profile", "id", "name", "player", "spotify_source"}:
                    raise Failure("Ongeldige speaker.")
                key = "default_speakers" if pid == "default" else "speakers"
                raw.setdefault(key, []).append({k: action[k] for k in ("id", "name", "player", "spotify_source")})
            elif op == "remove_speaker":
                if set(action) != {"action", "profile", "id"} or action["id"] == "default" or action["id"] not in outputs(profiles[pid]):
                    raise Failure("Onbekende of vaste speaker.")
                store = private_json(ALARMS_FILE, {"alarms": [], "defaults": {}})
                if any(a["profile"] == pid and a["speaker"] == action["id"] for a in store["alarms"]) or pid + "/" + action["id"] in store["defaults"]:
                    raise Failure("Verwijder eerst wekkers en standaardbron voor deze speaker.")
                key = "default_speakers" if pid == "default" else "speakers"
                raw[key] = [x for x in raw.get(key, []) if x["id"] != action["id"]]
            else:
                raise Failure("Onbekende profielactie.")
        profiles = profile_configs(c)
        schedule_settings(profiles)  # Do not invalidate an existing override, protection or source rule.
        write_private_json(CONFIG, c)
    return {"profiles": [
        {"id": pid, "name": pc["profile_name"], "pin": bool(pc.get("pin_hash")),
         "spotify_player": pc["spotify_player"], "spotify": spotify_link_info(pid), "spotify_rebind": True, "max_volume": round(pc.get("max_volume", 1)*100),
         "speakers": list(outputs(pc).values())}
        for pid, pc in profiles.items()
    ]}


def admin_volume(value):
    if type(value) is not int or not 0 <= value <= 100:
        raise Failure("Volume moet 0–100% zijn.")
    return value / 100


def spotify_token_path(profile):
    if not isinstance(profile,str) or not PROFILE_ID.fullmatch(profile):
        raise Failure("Ongeldige profiel-ID.")
    return ROOT / ("spotify-token.json" if profile == "default" else "spotify-token-" + profile + ".json")



def spotify_link_info(pid):
    try:
        data = private_json(spotify_token_path(pid), {})
        account = data.get("account") or {}
        return {"linked": bool(data.get("refresh_token") and data.get("client_id")),
                "name": str(account.get("name") or "")[:200],
                "client_id": str(data.get("client_id") or "")[:32]}
    except (Failure, AttributeError, OSError):
        return {"linked": False, "name": "", "client_id": ""}


def admin_entities(c):
    # Reuse the NUC's already-authorized HA connection. No HA secrets are returned.
    token = os.environ.get("PAPERPANEL_HA_TOKEN", "").strip()
    if not token and HA_TOKEN.is_file() and not HA_TOKEN.is_symlink():
        token = HA_TOKEN.read_text().strip()
    if not token:
        raise Failure("Geen lokaal HA-token.")
    states = App(c, token).request("/api/states", limit=12_000_000)
    if not isinstance(states, list):
        raise Failure("Ongeldige HA-entiteiten.")
    entities = []
    configured = {p["spotify_player"] for p in profile_configs(c).values()}
    for state in states:
        eid = state.get("entity_id", "")
        if not ENTITY.fullmatch(eid):
            continue
        a = state.get("attributes", {})
        name = str(a.get("friendly_name") or eid)[:120]
        sources = a.get("source_list") or []
        sources = [x for x in sources if isinstance(x, str) and 0 < len(x) <= 200][:200] if isinstance(sources, list) else []
        # The REST state does not expose integration registry ownership.
        # Mark likely Spotify accounts; keep all entities selectable.
        is_spotify = eid in configured or "spotify" in eid.lower() or name.lower().startswith("spotify ")
        entities.append({"id":eid,"name":name,"spotify":is_spotify,"sources":sources,
                         "state":str(state.get("state",""))[:40]})
    return {"entities":sorted(entities,key=lambda x:(x["name"].casefold(),x["id"]))}


def admin_spotify(c, action):
    profiles = profile_configs(c)
    if not isinstance(action, dict):
        raise Failure("Ongeldige Spotify-actie.")
    pid, op = action.get("profile"), action.get("action")
    if not isinstance(pid,str) or pid not in profiles:
        raise Failure("Onbekend profiel.")
    path = spotify_token_path(pid)
    pending = ROOT / (".spotify-pending-" + pid + ".json")
    if op == "begin" and set(action) == {"action","profile","client_id"}:
        flow, url = begin_authorization(action["client_id"])
        flow["entity"] = profiles[pid]["spotify_player"]
        write_private_json(pending, flow)
        return {"url":url,"flow":flow["state"]}
    state = private_json(pending, {})
    if not state or state.get("expires",0) < time.time():
        pending.unlink(missing_ok=True)
        raise Failure("Spotify-koppeling verlopen. Start opnieuw.")
    if state.get("entity") != profiles[pid]["spotify_player"] or not isinstance(action.get("flow"),str) or not hmac.compare_digest(action["flow"],state["state"]):
        raise Failure("Spotify-koppeling hoort niet bij deze aanvraag.")
    if op == "cancel" and set(action) == {"action","profile","flow"}:
        pending.unlink(missing_ok=True)
        return {"ok":True}
    if op == "exchange" and set(action) == {"action","profile","flow","callback"} and "verifier" in state:
        # Consume the verifier exactly once, including failures.
        pending.unlink(missing_ok=True)
        data = complete_authorization(state,action["callback"],path)
        write_private_json(pending,{"state":state["state"],"entity":state["entity"],
                                    "expires":time.time()+600,"token":data})
        return {"account":data["account"]}
    if op == "confirm" and set(action) == {"action","profile","flow"} and "token" in state:
        # Do not silently link the same Spotify identity to different profiles.
        ident = state["token"]["account"]["id"]
        for other in profiles:
            if other == pid:
                continue
            saved = private_json(spotify_token_path(other), {})
            if (saved.get("account") or {}).get("id") == ident:
                raise Failure("Dit Spotify-account is al aan een ander profiel gekoppeld.")
        write_private_json(path,state["token"])
        pending.unlink(missing_ok=True)
        return {"ok":True,"account":state["token"]["account"]}
    raise Failure("Ongeldige Spotify-actie.")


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

# Schedule policy is administrator-only. UI-facing alarm records are never allowed
# to alter the policy, entity IDs, or a profile's permissions.
SCHEDULE_CLOCK = re.compile(r"^(?:[01][0-9]|2[0-3]):[0-5][0-9]$")
DEFAULT_QUIET = ["20:30-07:00"]
SCHEDULE_FILE = ROOT / "schedule-settings.json"
ALARMS_FILE = ROOT / "alarms.json"


def minute_of_day(clock):
    if not isinstance(clock, str) or not SCHEDULE_CLOCK.fullmatch(clock):
        raise Failure("Gebruik HH:MM (24-uursnotatie).")
    hour, minute = map(int, clock.split(":"))
    return hour * 60 + minute


def private_json(path, default):
    if not path.exists():
        return default
    if path.is_symlink() or not path.is_file() or path.stat().st_size > 512_000:
        raise Failure("Ongeldig planningsbestand; controleer instellingen lokaal.")
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise Failure("Planningsbestand onleesbaar.") from None


def write_private_json(path, data):
    with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            json.dump(data, handle, ensure_ascii=False, indent=2)
            handle.flush()
            os.fsync(handle.fileno())
            handle.close()
            os.replace(temp, path)
            fd = os.open(path.parent, os.O_RDONLY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        finally:
            temp.unlink(missing_ok=True)


SOURCE_ID = re.compile(r"^pp:source:([a-z0-9][a-z0-9_-]{0,31})$")


def extra_sources(profiles, raw):
    if not isinstance(raw, list) or len(raw) > 80:
        raise Failure("Ongeldige mediabronnen.")
    ids = set()
    for item in raw:
        if not isinstance(item, dict) or set(item) != {"id", "title", "kind", "content_id", "profiles", "speakers"}:
            raise Failure("Ongeldige mediabronvelden.")
        ident, title, kind, content = (item[k] for k in ("id", "title", "kind", "content_id"))
        if not isinstance(ident, str) or not PROFILE_ID.fullmatch(ident) or ident in ids or not isinstance(title, str) or not title.strip() or len(title) > 80 or not isinstance(content, str) or len(content) > 500:
            raise Failure("Ongeldige mediabron.")
        if kind == "radio":
            valid = re.fullmatch(r"media-source://radio_browser/[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}", content)
        elif kind == "preset":
            valid = re.fullmatch(r"[1-9][0-9]?", content)
        elif kind == "local":
            valid = re.fullmatch(r"media-source://media_source/local/[A-Za-z0-9_./% -]+", content) and ".." not in content and "%2e" not in content.lower() and Path(content).suffix.lower() in (".wav", ".mp3", ".flac", ".ogg", ".m4a", ".aac")
        elif kind == "assistant":
            # Use a HA Music Assistant media_player mapped by the admin.
            # MA playlist provider URIs (including Navidrome/Subsonic) only.
            valid = re.fullmatch(r"media_player\.[a-z0-9_]+\|[A-Za-z0-9_:-]+://playlist/[A-Za-z0-9_./:-]+", content)
        else:
            valid = False
        if not valid:
            raise Failure("Ongeldige bron-ID voor " + title)
        selected, speakers = item["profiles"], item["speakers"]
        if not isinstance(selected, list) or not selected or any(not isinstance(pid, str) or pid not in profiles for pid in selected):
            raise Failure("Kies bekende profielen.")
        allowed = {out["player"] for pid in selected for out in outputs(profiles[pid]).values()}
        if not isinstance(speakers, list) or not speakers or any(not isinstance(player, str) or player not in allowed for player in speakers):
            raise Failure("Kies bekende speakers.")
        if kind == "assistant" and len(speakers) != 1:
            raise Failure("Music Assistant-bron vereist één expliciet gekoppelde fysieke speaker.")
        ids.add(ident)
    return raw


def source_target(target):
    return isinstance(target, str) and bool(SOURCE_ID.fullmatch(target))


def alarm_target(target):
    return source_target(target) or bool(uri(target) and target.startswith("spotify:playlist:"))


def schedule_settings(profiles, supplied=None):
    raw = private_json(SCHEDULE_FILE, {}) if supplied is None else supplied
    if not isinstance(raw, dict) or set(raw) - {"timezone", "profiles", "protected_speakers", "sources"}:
        raise Failure("Ongeldige stille-uren-instellingen.")
    tz = raw.get("timezone", "Europe/Amsterdam")
    if not isinstance(tz, str) or len(tz) > 80:
        raise Failure("Ongeldige tijdzone.")
    try:
        ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError):
        raise Failure("Gebruik een geldige IANA-tijdzone.") from None
    data = raw.get("profiles", {})
    if not isinstance(data, dict):
        raise Failure("Ongeldige profielinstellingen.")
    protected = raw.get("protected_speakers", {})
    allowed = {out["player"] for pc in profiles.values() for out in outputs(pc).values()}
    if not isinstance(protected, dict) or set(protected) - allowed:
        raise Failure("Kies een bekende speaker.")
    for player, slots in protected.items():
        if not isinstance(slots, list) or not slots or len(slots) > 12:
            raise Failure("Geef minimaal één tijdslot op.")
        for slot in slots:
            if not isinstance(slot, str) or len(slot.split("-")) != 2:
                raise Failure("Gebruik tijdsloten zoals 20:30-07:00.")
            start, end = map(minute_of_day, slot.split("-"))
            if start == end:
                raise Failure("Begin- en eindtijd moeten verschillen.")
    result = {"timezone": tz, "profiles": {}, "protected_speakers": protected, "sources": extra_sources(profiles, raw.get("sources", []))}
    for pid, pc in profiles.items():
        rule = data.get(pid, {})
        if not isinstance(rule, dict) or set(rule) - {"role", "quiet", "override"}:
            raise Failure("Ongeldige profielinstellingen.")
        role = rule.get("role", "child")
        slots = rule.get("quiet", DEFAULT_QUIET if role == "child" else [])
        override = rule.get("override", False)
        if role not in ("child", "parent") or type(override) is not bool or not isinstance(slots, list) or len(slots) > 12:
            raise Failure("Ongeldige stille-uren-instellingen.")
        for slot in slots:
            if not isinstance(slot, str) or len(slot.split("-")) != 2:
                raise Failure("Gebruik tijdsloten zoals 20:30-07:00.")
            start, end = map(minute_of_day, slot.split("-"))
            if start == end:
                raise Failure("Begin- en eindtijd moeten verschillen.")
        if override and (role != "parent" or not pc.get("pin_hash")):
            raise Failure("Override alleen voor een ouderprofiel met pincode.")
        result["profiles"][pid] = {"role": role, "quiet": list(slots), "override": override}
    return result


def in_quiet(slots, local):
    minute = local.hour * 60 + local.minute
    for slot in slots:
        start, end = map(minute_of_day, slot.split("-"))
        if (start <= minute < end if start < end else minute >= start or minute < end):
            return True
    return False


def quiet_reason(profiles, settings, profile_id, player, now):
    local = now.astimezone(ZoneInfo(settings["timezone"]))
    rule = settings["profiles"][profile_id]
    if in_quiet(rule["quiet"], local):
        return "Stille uren voor dit profiel."
    if rule["role"] == "parent" and rule["override"]:
        return None
    if in_quiet(settings.get("protected_speakers", {}).get(player, []), local):
        return "Stille uren voor deze speaker."
    return None


def alarm_fields(raw):
    if not isinstance(raw, dict):
        raise Failure("Ongeldige wekker.")
    expected = {"name", "time", "days", "target", "ramp", "duration", "volume", "enabled", "snooze"}
    if set(raw) not in (expected, expected | {"repeat", "date"}):
        raise Failure("Ongeldige wekkervelden.")
    raw = dict(raw)
    raw.setdefault("repeat", True)
    raw.setdefault("date", None)
    if type(raw["repeat"]) is not bool:
        raise Failure("Ongeldige herhaling.")
    if raw["repeat"]:
        if raw["date"] is not None:
            raise Failure("Een herhaalde wekker heeft geen datum.")
    else:
        if not isinstance(raw["date"], str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", raw["date"]):
            raise Failure("Kies een datum (JJJJ-MM-DD).")
        try:
            datetime.fromisoformat(raw["date"])
        except ValueError:
            raise Failure("Ongeldige datum.")
    name = raw["name"]
    if not isinstance(name, str) or not name.strip() or len(name.strip()) > 40:
        raise Failure("Geef de wekker een naam van maximaal 40 tekens.")
    minute_of_day(raw["time"])
    days = raw["days"]
    if not isinstance(days, list) or (raw["repeat"] and not days) or (not raw["repeat"] and days) or len(days) > 7 or any(type(day) is not int or not 0 <= day <= 6 for day in days) or len(set(days)) != len(days):
        raise Failure("Kies minimaal één weekdag.")
    target = raw["target"]
    if target not in ("resume", "default") and not alarm_target(target):
        raise Failure("Kies een Spotify-playlist of toegestane bron.")
    ramp, duration, volume = raw["ramp"], raw["duration"], raw["volume"]
    if type(ramp) is not int or type(duration) is not int or type(volume) is not int or not 1 <= ramp <= 60 or not ramp <= duration <= 180 or not 1 <= volume <= 100:
        raise Failure("Opbouw 1–60 min, duur minimaal opbouw (max. 180 min), volume 1–100%.")
    if type(raw["snooze"]) is not int or not 1 <= raw["snooze"] <= 120:
        raise Failure("Snooze 1–120 minuten.")
    if type(raw["enabled"]) is not bool:
        raise Failure("Ongeldige wekkerstatus.")
    return dict(raw, name=name.strip(), days=sorted(days))


def alarm_due_on(alarm, day):
    return day.weekday() in alarm["days"] if alarm.get("repeat", True) else day.isoformat() == alarm["date"]


def alarm_occurrences(alarm):
    return [day * 1440 + minute_of_day(alarm["time"]) for day in alarm["days"]]


def conflict_offsets(first, second):
    # Positive means the other starts later, negative means earlier. Check
    # weekly wraparound (Sunday -> Monday) and duration, not just timestamps.
    result = set()
    if not first.get("repeat", True) or not second.get("repeat", True):
        # If either alarm is dated, check only the real date and its neighbours.
        anchor = datetime.fromisoformat((first if not first.get("repeat", True) else second)["date"]).date()
        days = [anchor + timedelta(days=d) for d in (-1, 0, 1)]
        for a in days:
            for b in days:
                if alarm_due_on(first, a) and alarm_due_on(second, b):
                    offset = (b-a).days*1440 + minute_of_day(second["time"]) - minute_of_day(first["time"])
                    if -max(second["duration"], 60) < offset < max(first["duration"], 60):
                        result.add(offset)
        return sorted(result)
    for a in alarm_occurrences(first):
        for b in alarm_occurrences(second):
            for shift in (-10080, 0, 10080):
                offset = b + shift - a
                if -max(second["duration"], 60) < offset < max(first["duration"], 60):
                    result.add(offset)
    return sorted(result)


def store_default(data, pid, speaker):
    target = data["defaults"].get(pid + "/" + speaker)
    return target if alarm_target(target) else None


class AlarmScheduler:
    def __init__(self, profiles, apps, path=ALARMS_FILE, policy=None, clock=None):
        self.profiles, self.apps, self.path = profiles, apps, path
        self.policy = policy or (lambda: schedule_settings(self.profiles))
        self.clock = clock or (lambda: datetime.now(timezone.utc))
        self.lock = threading.RLock()
        self.stop_event = threading.Event()
        self.active = {}
        self.snoozed = {}
        self.direct_audio = {}
        self.last_tick = self.clock()
        self.last_quiet = 0

    def rules(self):
        return self.policy()

    def source_for(self, app, target):
        return next((x for x in self.rules().get("sources", []) if "pp:source:" + x["id"] == target
                     and app.c["profile_id"] in x["profiles"] and app.c["player"] in x["speakers"]), None)

    def source_items(self, app):
        return [{"uri": "pp:source:" + x["id"], "title": x["title"], "kind": "source",
                 "subtitle": {"radio":"Radio Browser", "preset":"Speakerpreset", "local":"Lokale audio", "assistant":"Music Assistant"}[x["kind"]],
                 "cover": None, "playable": True, "alarm": x["kind"] != "assistant"}
                for x in self.rules().get("sources", []) if app.c["profile_id"] in x["profiles"] and app.c["player"] in x["speakers"]]

    def target_available(self, app, target):
        if source_target(target):
            item = self.source_for(app, target)
            return bool(item and item["kind"] != "assistant")
        return app.catalog.is_playable(target)

    def blocked(self, app, now=None):
        return quiet_reason(self.profiles, self.rules(), app.c.get("profile_id", "default"), app.c["player"], now or self.clock())

    def app_for(self, alarm):
        return self.apps.get(alarm["profile"], {}).get(alarm["speaker"])

    def same_resource(self, a, b):
        left, right = self.app_for(a), self.app_for(b)
        return bool(left and right and (left.c["player"] == right.c["player"] or left.c["spotify_player"] == right.c["spotify_player"]))

    def load(self):
        data = private_json(self.path, {"alarms": [], "claims": {}, "results": {}, "defaults": {}})
        if not isinstance(data, dict) or set(data) != {"alarms", "claims", "results", "defaults"} or not isinstance(data["alarms"], list) or len(data["alarms"]) > 100 or not isinstance(data["claims"], dict) or not isinstance(data["results"], dict) or not isinstance(data["defaults"], dict):
            raise Failure("Ongeldige wekkeropslag.")
        ids = set()
        for alarm in data["alarms"]:
            if not isinstance(alarm, dict) or not {"id", "profile", "speaker", "created"} <= set(alarm):
                raise Failure("Ongeldige opgeslagen wekker.")
            if not isinstance(alarm["id"], str) or not re.fullmatch(r"[a-f0-9]{32}", alarm["id"]) or alarm["id"] in ids or not isinstance(alarm["created"], (int, float)):
                raise Failure("Ongeldige opgeslagen wekker.")
            if not isinstance(alarm["profile"], str) or not isinstance(alarm["speaker"], str):
                raise Failure("Ongeldige opgeslagen wekker.")
            alarm.update(alarm_fields({k: v for k, v in alarm.items() if k not in ("id", "profile", "speaker", "created")}))
            ids.add(alarm["id"])
        return data

    def conflict_text(self, candidate, alarms):
        messages = []
        rules = self.rules()
        app = self.app_for(candidate)
        # Evaluate all scheduled starts over the next seven local calendar days.
        local = self.clock().astimezone(ZoneInfo(rules["timezone"]))
        dates = [local.date() + timedelta(days=day) for day in range(7)] if candidate.get("repeat", True) else [datetime.fromisoformat(candidate["date"]).date()]
        for date in dates:
            if not alarm_due_on(candidate, date):
                continue
            start = datetime.combine(date, datetime.min.time(), local.tzinfo) + timedelta(minutes=minute_of_day(candidate["time"]))
            # Flag even a quiet-hours boundary within the planned reservation.
            if any(quiet_reason(self.profiles, rules, candidate["profile"], app.c["player"], (start + timedelta(minutes=m)).astimezone(timezone.utc)) for m in range(candidate["duration"])):
                messages.append("Dit tijdslot raakt stille uren; de wekker wordt dan niet gestart of stopt bij de grens.")
                break
        for other in alarms:
            if other["id"] == candidate["id"] or not other["enabled"] or not self.same_resource(candidate, other):
                continue
            offsets = conflict_offsets(candidate, other)
            if not offsets:
                continue
            who = self.profiles.get(other["profile"], {}).get("profile_name", "Ander profiel")
            for offset in offsets[:2]:
                label = who + " (" + other["name"] + ")"
                if offset < 0:
                    messages.append(f"{label} heeft ook een wekker: {abs(offset)} min eerder. " + ("Die gaat voor tijdens opbouw." if -offset < other["ramp"] else "Opbouw normaal voorbij."))
                elif offset > 0:
                    messages.append(f"{label} heeft ook een wekker: {offset} min later. " + ("Deze gaat voor tijdens opbouw." if offset < candidate["ramp"] else "Opbouw normaal voorbij."))
                else:
                    earlier = (other["created"], other["id"]) < (candidate["created"], candidate["id"])
                    messages.append(f"{label} heeft dezelfde tijd; {'die' if earlier else 'deze'} wekker gaat voor.")
        return messages[:8]

    def list_for(self, app):
        with self.lock:
            data = self.load()
            pid, speaker = app.c["profile_id"], app.c["speaker_id"]
            alarms = []
            for a in data["alarms"]:
                if (a["profile"], a["speaker"]) == (pid, speaker):
                    alarms.append(dict(a, warnings=self.conflict_text(a, data["alarms"]), result=data["results"].get(a["id"])))
            active = [{"id": a["id"], "name": a["name"]} for a in
                      [r["alarm"] for r in self.active.copy().values()] + [r["alarm"] for r in self.snoozed.copy().values()]
                      if (a["profile"], a["speaker"]) == (pid, speaker)]
            return {"alarms": alarms, "timezone": self.rules()["timezone"], "speaker": app.c["spotify_source"],
                    "quiet": self.blocked(app), "max_volume": round(float(app.c.get("max_volume", 1))*100),
                    "default_target": store_default(data, pid, speaker), "active": active,
                    "today": self.clock().astimezone(ZoneInfo(self.rules()["timezone"])).date().isoformat(),
                    "sources": [x for x in self.source_items(app) if x["alarm"]],
                "tomorrow": (self.clock().astimezone(ZoneInfo(self.rules()["timezone"])).date() + timedelta(days=1)).isoformat()}

    def edit(self, app, data):
        if not isinstance(data, dict) or data.get("action") not in ("preview", "save", "delete", "default", "snooze", "stop"):
            raise Failure("Onbekende wekkeractie.")
        action, ident = data["action"], data.get("id")
        if ident is not None and (not isinstance(ident, str) or not re.fullmatch(r"[a-f0-9]{32}", ident)):
            raise Failure("Onbekende wekker.")
        pid, speaker = app.c["profile_id"], app.c["speaker_id"]
        if action in ("snooze", "stop"):
            return self.alarm_control(app, ident, action)
        with self.lock:
            store = self.load()
            existing = next((a for a in store["alarms"] if a["id"] == ident), None)
            if ident is not None and (not existing or (existing["profile"], existing["speaker"]) != (pid, speaker)):
                raise Failure("Onbekende wekker.")
            if action == "default":
                target = data.get("target")
                if target is None:
                    store["defaults"].pop(pid + "/" + speaker, None)
                    write_private_json(self.path, store)
                    return {"ok": True}
                if not alarm_target(target) or not self.target_available(app, target):
                    raise Failure("Kies een playlist of toegestane bron uit je bibliotheek.")
                store["defaults"][pid + "/" + speaker] = target
                write_private_json(self.path, store)
                return {"ok": True}
            if action == "delete":
                if not existing:
                    raise Failure("Onbekende wekker.")
                store["alarms"].remove(existing)
                store["claims"].pop(ident, None)
                store["results"].pop(ident, None)
                write_private_json(self.path, store)
                return {"ok": True}
            raw = alarm_fields(data.get("alarm"))
            if not raw["repeat"] and raw["enabled"]:
                local = self.clock().astimezone(ZoneInfo(self.rules()["timezone"]))
                scheduled = datetime.fromisoformat(raw["date"] + "T" + raw["time"]).replace(tzinfo=local.tzinfo)
                if scheduled.astimezone(timezone.utc) <= self.clock():
                    raise Failure("Kies een datum en tijd in de toekomst.")
                if scheduled.astimezone(timezone.utc).astimezone(local.tzinfo).replace(tzinfo=None) != scheduled.replace(tzinfo=None):
                    raise Failure("Deze lokale tijd bestaat niet (zomertijd).")
            if raw["volume"] > round(float(app.c.get("max_volume", 1))*100):
                raise Failure("Wekkervolume boven de toegestane profiellimiet.")
            if raw["target"] == "default" and not store_default(store, pid, speaker):
                raise Failure("Stel eerst een standaard wekkerplaylist in.")
            if raw["target"] not in ("resume", "default") and (source_target(raw["target"]) or not (existing and existing["target"] == raw["target"])) and not self.target_available(app, raw["target"]):
                raise Failure("Selecteer een toegestane bron uit je bibliotheek.")
            created = existing["created"] if existing else max(self.clock().timestamp(), max((a["created"] for a in store["alarms"]), default=0)+0.000001)
            candidate = dict(raw, id=ident or secrets.token_hex(16), profile=pid, speaker=speaker, created=created)
            warnings = self.conflict_text(candidate, store["alarms"])
            if action == "preview":
                return {"warnings": warnings}
            if warnings and data.get("confirm") != warnings:
                return {"ok": False, "warnings": warnings}
            # Give an alarm edited in the current minute no opportunity to fire
            # immediately, even if the worker has not processed that minute yet.
            local = self.clock().astimezone(ZoneInfo(self.rules()["timezone"]))
            if not existing or existing["time"] != candidate["time"] or candidate["time"] == local.strftime("%H:%M"):
                store["claims"][candidate["id"]] = local.date().isoformat() + " " + local.strftime("%H:%M")
            if existing:
                store["alarms"].remove(existing)
            elif len(store["alarms"]) >= 100:
                raise Failure("Maximum aantal wekkers bereikt.")
            store["alarms"].append(candidate)
            write_private_json(self.path, store)
            return {"ok": True, "warnings": warnings}

    def result(self, ident, result):
        with self.lock:
            store = self.load()
            alarm = next((a for a in store["alarms"] if a["id"] == ident), None)
            if alarm:
                store["results"][ident] = result
                if not alarm["repeat"] and ident not in self.active and ident not in self.snoozed and store["claims"].get(ident) == alarm["date"] + " " + alarm["time"]:
                    alarm["enabled"] = False
                write_private_json(self.path, store)

    def prior_conflict(self, alarm, alarms, local, claims=None):
        # A previous reservation wins even if it failed, was interrupted or
        # the server came online late; no surprise second alarm.
        current_start = local.date().toordinal() * 1440 + minute_of_day(alarm["time"])
        for other in alarms:
            if other["id"] == alarm["id"] or not self.same_resource(alarm, other):
                continue
            if not other["enabled"] and (other.get("repeat", True) or (claims or {}).get(other["id"]) != other["date"] + " " + other["time"]):
                continue
            for delta in (0, -1):
                day = local.date() + timedelta(days=delta)
                if not alarm_due_on(other, day):
                    continue
                other_start = day.toordinal() * 1440 + minute_of_day(other["time"])
                if other_start <= current_start < other_start + other["ramp"]:
                    if other_start < current_start or (other["created"], other["id"]) < (alarm["created"], alarm["id"]):
                        return True
        return False

    def tick(self, now=None):
        now = now or self.clock()
        # A restart or long scheduling delay never catches up on missed alarms.
        last = self.last_tick
        self.last_tick = now
        rules = self.rules()
        local = now.astimezone(ZoneInfo(rules["timezone"]))
        boundary = now.replace(second=0, microsecond=0)
        if last < boundary <= now and 0 < (now-last).total_seconds() <= 15 and (now-boundary).total_seconds() <= 10:
            due = []
            with self.lock:
                store = self.load()
                key = local.date().isoformat() + " " + local.strftime("%H:%M")
                for alarm in sorted(store["alarms"], key=lambda a: (a["created"], a["id"])):
                    if not alarm["enabled"] or alarm["time"] != local.strftime("%H:%M") or not alarm_due_on(alarm, local.date()) or store["claims"].get(alarm["id"]) == key:
                        continue
                    app = self.app_for(alarm)
                    store["claims"][alarm["id"]] = key
                    if not app:
                        store["results"][alarm["id"]] = "Speaker of profiel niet meer beschikbaar."
                    elif self.prior_conflict(alarm, store["alarms"], local, store["claims"]):
                        store["results"][alarm["id"]] = "Overgeslagen: eerdere wekker heeft voorrang."
                    elif self.blocked(app, now):
                        store["results"][alarm["id"]] = "Overgeslagen: stille uren."
                    else:
                        store["results"][alarm["id"]] = "In behandeling."
                        due.append((alarm, app))
                pending = {a["id"] for a, _ in due}
                for alarm in store["alarms"]:
                    if not alarm["repeat"] and alarm["id"] not in pending and store["claims"].get(alarm["id"]) == key and alarm["date"] + " " + alarm["time"] == key:
                        if alarm["id"] not in self.active and alarm["id"] not in self.snoozed:
                            alarm["enabled"] = False
                if store != self.load():
                    write_private_json(self.path, store)
            for alarm, app in due:
                # The claim is persisted before any HA action. No retries after
                # a failed start. A late start is less safe than a missed alarm.
                self.start(alarm, app, boundary)
        self.process_snoozes(self.clock())
        self.advance(self.clock())
        # Retire missed one-time alarms, including after downtime. Never catch up.
        with self.lock:
            store = self.load()
            changed = False
            for alarm in store["alarms"]:
                if alarm["repeat"] or not alarm["enabled"] or alarm["id"] in self.active or alarm["id"] in self.snoozed:
                    continue
                scheduled = alarm["date"] + " " + alarm["time"]
                if scheduled < local.strftime("%Y-%m-%d %H:%M") or (scheduled == local.strftime("%Y-%m-%d %H:%M") and local.second > 10):
                    alarm["enabled"] = False
                    store["claims"][alarm["id"]] = scheduled
                    store["results"][alarm["id"]] = "Eenmalige wekker voorbij of gemist."
                    changed = True
            if changed:
                write_private_json(self.path, store)
        if time.monotonic() - self.last_quiet >= 20:
            self.last_quiet = time.monotonic()
            self.enforce_quiet(now, rules)

    def active_for(self, app):
        for run in self.active.copy().values():
            if run["app"] is app:
                a = run["alarm"]
                return {"id": a["id"], "name": a["name"], "snooze": a["snooze"], "state": "ringing"}
        for run in self.snoozed.copy().values():
            if run["app"] is app:
                a = run["alarm"]
                return {"id": a["id"], "name": a["name"], "snooze": a["snooze"], "state": "snoozed"}
        return None

    def manual_control(self, app, command):
        if command not in ("play", "pause", "previous", "next", "media", "playlist", "seek", "volume"):
            return
        for collection in (self.active, self.snoozed):
            for ident, run in list(collection.copy().items()):
                if run["app"].c["player"] == app.c["player"] or run["app"].c["spotify_player"] == app.c["spotify_player"]:
                    collection.pop(ident, None)
                    self.result(ident, "Handmatige bediening; wekkerregeling gestopt.")

    def alarm_control(self, app, ident, action):
        with app.command_lock:
            run = self.active.get(ident) or self.snoozed.get(ident)
            if not run or run["app"] is not app:
                raise Failure("Deze wekker is niet actief.")
            alarm = run["alarm"]
            if ident in self.active:
                local, sp = app.sources()
                if (local if run.get("direct") else sp).get("state") in ("playing", "buffering"):
                    app.call("media_pause", app.c["player"])
                self.active.pop(ident, None)
            self.snoozed.pop(ident, None)
            if action == "snooze":
                self.snoozed[ident] = {"alarm": alarm, "app": app, "due": self.clock() + timedelta(minutes=alarm["snooze"])}
                message = f"Snooze: {alarm['snooze']} minuten."
            else:
                message = "Wekker gestopt."
            self.result(ident, message)
            return {"ok": True}

    def process_snoozes(self, now):
        for ident, run in list(self.snoozed.items()):
            if now < run["due"]:
                continue
            with run["app"].command_lock:
                if self.snoozed.get(ident) is not run:
                    continue
                self.snoozed.pop(ident, None)
                with self.lock:
                    enabled = any(a["id"] == ident and a["enabled"] for a in self.load()["alarms"])
                if enabled and 0 <= (now - run["due"]).total_seconds() <= 10:
                    self.start(run["alarm"], run["app"], run["due"])
                else:
                    self.result(ident, "Snooze gemist of uitgeschakeld.")

    def start(self, alarm, app, boundary):
        try:
            with app.command_lock:
                if (self.clock() - boundary).total_seconds() > 15 or self.blocked(app):
                    raise Failure("Te laat of stille uren.")
                with self.lock:
                    saved = next((a for a in self.load()["alarms"] if a["id"] == alarm["id"]), None)
                if saved != alarm or not saved["enabled"]:
                    raise Failure("Wekker gewijzigd of uitgeschakeld.")
                for sleep in self.snoozed.copy().values():
                    if self.same_resource(alarm, sleep["alarm"]):
                        raise Failure("Eerdere wekker snoozet.")
                previous = None
                for other_id, other in self.active.copy().items():
                    if not self.same_resource(alarm, other["alarm"]):
                        continue
                    if (self.clock() - other["start"]).total_seconds() < other["alarm"]["ramp"] * 60:
                        raise Failure("Eerdere wekker bouwt volume op.")
                    if other["app"].c["player"] != app.c["player"]:
                        raise Failure("Spotify-account is nog in gebruik op een andere speaker.")
                    previous = (other_id, other)
                target = alarm["target"]
                if target == "default":
                    with self.lock:
                        target = store_default(self.load(), alarm["profile"], alarm["speaker"])
                direct = self.source_for(app, target) if source_target(target) else None
                if source_target(target) and (not direct or direct["kind"] == "assistant"):
                    raise Failure("Wekkerbron niet toegestaan.")
                local, sp = app.sources()
                spotify = app.state(app.c["spotify_player"]) if not direct else {}
                if not direct and spotify.get("attributes", {}).get("source") != app.c["spotify_source"]:
                    raise Failure("Spotify-uitgang niet vooraf bevestigd.")
                if local.get("state") in ("unavailable", "unknown", "off") or not app.feature_player(local, {}, 4, "volume_level")[0]:
                    raise Failure("Speaker niet beschikbaar of volume niet instelbaar.")
                if (local.get("state") in ("playing", "buffering") or sp.get("state") in ("playing", "buffering")) and previous is None:
                    raise Failure("Speaker speelt al; bestaande muziek wordt niet overgenomen.")
                if target not in ("resume",) and not alarm_target(target):
                    raise Failure("Geen standaard wekkerplaylist ingesteld.")
                if target == "resume" and sp.get("state") not in ("paused", "playing"):
                    raise Failure("Geen gepauzeerde Spotify-muziek op deze speaker.")
                # First set and CONFIRM the actual physical speaker is at zero,
                # before changing its Spotify source or issuing any play action.
                app.call("volume_set", app.c["player"], volume_level=0)
                app.confirm_zero()
                # Unattended alarms NEVER transfer a Spotify account between
                # rooms, since select_source can resume old playback.
                if not direct and app.state(app.c["spotify_player"]).get("attributes", {}).get("source") != app.c["spotify_source"]:
                    raise Failure("Spotify-uitgang gewijzigd.")
                app.confirm_zero()
                if self.blocked(app) or (self.clock() - boundary).total_seconds() > 25:
                    raise Failure("Te laat of stille uren.")
                if direct:
                    app.play_extra(direct, unattended=True)
                elif target == "resume":
                    self.direct_audio.pop(app.c["player"], None)
                    app.call("media_play", app.c["spotify_player"])
                else:
                    self.direct_audio.pop(app.c["player"], None)
                    app.call("play_media", app.c["spotify_player"], media_content_type="playlist", media_content_id=target)
                try:
                    app.confirm_zero()
                    if self.blocked(app):
                        raise Failure("Stille uren begonnen.")
                except Exception:
                    # Some devices restore the previous volume when playback
                    # starts. Abort rather than continuing an unsafe ramp.
                    app.call("media_pause", app.c["player"])
                    raise
                if previous:
                    self.active.pop(previous[0], None)
                    self.result(previous[0], "Volgende wekker heeft overgenomen.")
                self.active[alarm["id"]] = {"alarm": alarm, "app": app, "start": self.clock(), "last_volume": 0.0, "last_step": 0, "started": False, "direct": direct, "source_marker": None}
            self.result(alarm["id"], "Gestart; zachte volumeopbouw.")
        except Failure:
            self.result(alarm["id"], "Niet gestart: speaker, volume, bron, voorrang of tijd niet veilig bevestigd.")
        except Exception:
            self.result(alarm["id"], "Niet gestart: verbindingsfout.")

    def advance(self, now):
        for ident, run in list(self.active.copy().items()):
            app, alarm = run["app"], run["alarm"]
            elapsed = (now - run["start"]).total_seconds()
            if elapsed < 0:
                continue
            if int(elapsed // 10) <= run["last_step"] and elapsed >= 10:
                continue
            try:
                with self.lock:
                    current = next((a for a in self.load()["alarms"] if a["id"] == ident), None)
                with app.command_lock:
                    if self.active.get(ident) is not run:
                        continue
                    local, sp = app.sources()
                    playing = local.get("state") in ("playing", "buffering") or sp.get("state") in ("playing", "buffering")
                    active_state = local if run.get("direct") else sp
                    if run.get("direct") and local.get("state") in ("playing", "buffering"):
                        attrs = local.get("attributes", {})
                        marker = (attrs.get("source"), attrs.get("media_content_id"))
                        if not marker[1] and run["source_marker"] is None and elapsed < 30 and not self.blocked(app):
                            if local.get("attributes", {}).get("volume_level") != 0:
                                app.call("media_pause", app.c["player"])
                                self.active.pop(ident, None)
                                self.result(ident, "Nulvolume niet bevestigd.")
                            continue
                        if not marker[1] or (run["source_marker"] is not None and run["source_marker"] != marker):
                            self.active.pop(ident, None)
                            if run["source_marker"] is None:
                                app.call("media_pause", app.c["player"])
                            self.result(ident, "Bron niet bevestigd of gewijzigd; wekker gestopt.")
                            continue
                        run["source_marker"] = marker
                    # Do not keep changing volume or pause unrelated audio if
                    # the user has stopped, changed source, or taken control.
                    if not current or not current["enabled"]:
                        if playing and active_state.get("state") in ("playing", "buffering"):
                            app.call("media_pause", app.c["player"])
                        self.active.pop(ident, None)
                        continue
                    if not playing or active_state.get("state") not in ("playing", "buffering"):
                        if not run["started"] and elapsed < 30 and not self.blocked(app):
                            continue
                        self.active.pop(ident, None)
                        self.result(ident, "Gestopt of andere bron.")
                        continue
                    run["started"] = True
                    if self.blocked(app) or (run.get("direct") and not self.source_for(app, "pp:source:" + run["direct"]["id"])) or elapsed >= alarm["duration"] * 60:
                        app.call("media_pause", app.c["player"])
                        self.active.pop(ident, None)
                        self.result(ident, "Afgelopen; gepauzeerd.")
                        continue
                    # A human volume change cancels the ramp. No automatic
                    # unmute, source switch, retry, or resume.
                    actual = local.get("attributes", {}).get("volume_level")
                    if not isinstance(actual, (int, float)) or abs(actual - run["last_volume"]) > 0.025:
                        if elapsed < 30:
                            app.call("media_pause", app.c["player"])
                        self.active.pop(ident, None)
                        self.result(ident, "Volume overgenomen; wekkerregeling gestopt.")
                        continue
                    step = int(elapsed // 10)
                    ceiling = min(alarm["volume"] / 100, float(app.c.get("max_volume", 1)))
                    desired = round(ceiling * min(1, elapsed / (alarm["ramp"] * 60)), 2)
                    if step > run["last_step"]:
                        run["last_step"] = step
                        if desired != run["last_volume"]:
                            app.call("volume_set", app.c["player"], volume_level=desired)
                            run["last_volume"] = desired
            except Exception:
                self.active.pop(ident, None)
                self.result(ident, "Wekkerregeling gestopt door verbindingsfout.")

    def enforce_quiet(self, now, rules):
        local = now.astimezone(ZoneInfo(rules["timezone"]))
        speakers = {}
        for choices in self.apps.values():
            for app in choices.values():
                player = app.c["player"]
                if in_quiet(rules["protected_speakers"].get(player, []), local):
                    speakers.setdefault(player, app)
        for player, app in speakers.items():
            try:
                with app.command_lock:
                    state = app.state(player)
                    if state.get("state") not in ("playing", "buffering"):
                        if not any(other.c["player"] == player and other.sources()[1].get("state") in ("playing", "buffering")
                                   for choices in self.apps.values() for other in choices.values()):
                            continue
                    parent = any(rules["profiles"][pid]["override"] and not self.blocked(other, now) and other.c["player"] == player
                                 and (other.sources()[1].get("state") in ("playing", "buffering") or self.direct_audio.get(player) is other)
                                 for pid, choices in self.apps.items() for other in choices.values())
                    if not parent:
                        app.call("media_pause", player)
            except Exception:
                pass
        for pid, choices in self.apps.items():
            if not in_quiet(rules["profiles"][pid]["quiet"], local):
                continue
            for app in choices.values():
                if app.c["player"] in speakers:
                    continue
                try:
                    with app.command_lock:
                        if app.sources()[1].get("state") in ("playing", "buffering") or (self.direct_audio.get(app.c["player"]) is app and app.state(app.c["player"]).get("state") in ("playing", "buffering")):
                            app.call("media_pause", app.c["player"])
                except Exception:
                    pass

    def loop(self):
        self.last_tick = self.clock()
        while not self.stop_event.wait(2):
            try:
                self.tick()
            except Exception:
                # Invalid settings or inaccessible state fail closed: do not
                # trigger an alarm. Preserve the service for diagnostics.
                self.last_tick = self.clock()


class App:
    def __init__(self, cfg, token):
        self.c, self.token = cfg, token
        self.command_lock = threading.RLock()
        self.scheduler = None
        self.art_lock = threading.Lock()
        self.art_cache = None
        self.art_path = None
        self.catalog = Catalog(self, spotify_token_path(cfg.get("profile_id", "default")))

    def request(self, path, body=None, raw=False, limit=2_000_000):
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
                data = res.read(limit+1)
                if len(data) > limit:
                    raise Failure("Home Assistant-antwoord te groot.")
                return json.loads(data)
        except HTTPError as e:
            if e.code == 403:
                raise Failure("Home Assistant: HTTP 403 (toegang geweigerd; controleer IP-ban en rechten).") from None
            if e.code == 401:
                raise Failure("Home Assistant: HTTP 401 (token geweigerd; probeer na controle python3 paperpanel.py ha-login).") from None
            if e.code == 404 and path.startswith("/api/states/"):
                entity = path[len("/api/states/"):]
                if ENTITY.fullmatch(entity):
                    raise EntityNotFound(entity) from None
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
        if self.scheduler and self.scheduler.direct_audio.get(self.c["player"]):
            if str(la.get("source", "")).lower() == "spotify":
                self.scheduler.direct_audio.pop(self.c["player"], None)
            else:
                return local, {}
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

    def check_quiet(self):
        if self.scheduler:
            reason = self.scheduler.blocked(self)
            if reason:
                raise Failure(reason)

    def confirm_zero(self):
        for _ in range(3):
            state = self.state(self.c["player"])
            level = state.get("attributes", {}).get("volume_level")
            if type(level) in (float, int) and 0 <= level <= 0.001:
                return
            time.sleep(0.5)
        raise Failure("Nulvolume niet bevestigd.")

    def play_extra(self, item, unattended=False):
        self.check_quiet()
        if item["kind"] == "assistant":
            if unattended:
                raise Failure("Music Assistant-wekker nog niet ondersteund.")
            entity, media = item["content_id"].split("|", 1)
            ma = self.state(entity)
            groups = ma.get("attributes", {}).get("group_members")
            if ma.get("state") in ("unavailable", "unknown", "off") or not isinstance(groups, list) or any(member != entity for member in groups):
                raise Failure("Music Assistant-speler niet beschikbaar of gegroepeerd.")
            self.check_quiet()
            self.request("/api/services/music_assistant/play_media", {"entity_id": entity, "media_id": media, "media_type": "playlist"})
        else:
            media_type = "music"
            if item["kind"] == "radio":
                media_type = "audio/mpeg"
            elif item["kind"] == "local":
                media_type = {".wav":"audio/wav", ".mp3":"audio/mpeg", ".flac":"audio/flac", ".ogg":"audio/ogg", ".m4a":"audio/mp4", ".aac":"audio/aac"}[Path(item["content_id"]).suffix.lower()]
            self.call("play_media", self.c["player"], media_content_type=media_type, media_content_id=item["content_id"])
        self.scheduler.direct_audio[self.c["player"]] = self

    def command(self, cmd, playlist=None, value=None, target=None):
        with self.command_lock:
            if cmd != "pause":
                self.check_quiet()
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
            if cmd == "media" and source_target(target):
                item = self.scheduler.source_for(self, target) if self.scheduler else None
                if not item:
                    raise Failure("Bron niet toegestaan voor dit profiel en deze speaker.")
                self.play_extra(item)
                return
            if cmd == "playlist" and any(p["id"] == playlist for p in self.c["playlists"]):
                target = "spotify:playlist:" + playlist
            elif cmd != "media" or not uri(target) or not self.catalog.is_playable(target):
                raise Failure("Onbekende actie of media-item.")
            if self.scheduler:
                self.scheduler.direct_audio.pop(self.c["player"], None)
            # Do not start a delayed playback after the old browser's
            # 25-second command timeout. Leave time for the final HA action.
            deadline = time.monotonic() + 15
            self.select_spotify_source(deadline)
            self.check_play_deadline(deadline)
            if self.scheduler:
                self.scheduler.direct_audio.pop(self.c["player"], None)
            self.call("play_media", self.c["spotify_player"], media_content_type=target.split(":")[1], media_content_id=target)

    def refresh_spotify_source(self):
        # Refresh HA's relatively slow Spotify device discovery on demand,
        # not on the normal status poll or during alarm processing.
        self.request("/api/services/homeassistant/update_entity",
                     {"entity_id": self.c["spotify_player"]})
        return self.state(self.c["spotify_player"]).get("attributes", {})

    def check_play_deadline(self, deadline):
        self.check_quiet()
        if time.monotonic() >= deadline:
            raise Failure("Speaker zoeken duurde te lang. Probeer opnieuw.")

    def select_spotify_source(self, deadline):
        self.check_play_deadline(deadline)
        entity = self.c["spotify_player"]
        source = self.c["spotify_source"]
        a = self.state(entity).get("attributes", {})
        # Keep the existing fast path when Spotify advertises the room, or
        # when both the selected source and actual physical playback agree.
        local = self.state(self.c["player"])
        sleeping = local.get("state") in ("off", "standby")
        listed = source in (a.get("source_list") or [])
        confirmed = a.get("source") == source
        active = local.get("state") in ("playing", "paused", "buffering")
        if not (confirmed and active) and (sleeping or not listed):
            # Some speakers expose network standby as idle.
            wakeable = sleeping or (local.get("state") == "idle" and not listed)
            # Only an explicitly supported power action, never media_play,
            # a dummy track or another room, to bring a device out of standby.
            if wakeable and int(local.get("attributes", {}).get("supported_features") or 0) & 128:
                self.check_play_deadline(deadline)
                self.call("turn_on", self.c["player"])
            # Allow the speaker time to re-register with Spotify Connect.
            # Three refreshes maximum for this user-initiated command.
            for attempt in range(3):
                if attempt:
                    time.sleep(3)
                self.check_play_deadline(deadline)
                a = self.refresh_spotify_source()
                if source in (a.get("source_list") or []):
                    break
                if a.get("source") == source and self.state(self.c["player"]).get("state") in ("playing", "paused", "buffering"):
                    break
            else:
                raise Failure("Speaker niet beschikbaar in Spotify Connect na automatisch zoeken. Wek de speaker via Home Assistant of de knop op de speaker en probeer opnieuw.")
        if a.get("source") != source:
            self.check_play_deadline(deadline)
            self.call("select_source", entity, source=source)
            # Refuse to play into an unconfirmed room. Force a fresh poll
            # once if HA has not yet registered the newly selected source.
            for attempt in range(10):
                self.check_play_deadline(deadline)
                if attempt == 2:
                    a = self.refresh_spotify_source()
                else:
                    a = self.state(entity).get("attributes", {})
                if a.get("source") == source:
                    break
                time.sleep(0.7)
            else:
                raise Failure("Spotify-uitgang nog niet bevestigd. Probeer opnieuw zodra de gekozen speaker actief is.")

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
                result = app.status()
                if app.scheduler:
                    try:
                        result["quiet"] = app.scheduler.blocked(app)
                        result["alarm_active"] = app.scheduler.active_for(app)
                    except Failure:
                        result["quiet"] = "Stille-uren-instellingen onleesbaar."
                self.js(result)
            elif path == "/api/alarms":
                if not app.scheduler:
                    raise Failure("Wekkerplanner niet beschikbaar.")
                self.js(app.scheduler.list_for(app))
            elif path == "/api/library":
                category = query.get("category", ["playlists"])[0]
                if category == "sources":
                    self.js({"items": app.scheduler.source_items(app) if app.scheduler else [], "warning": None})
                else:
                    self.js(app.catalog.library(category, query.get("refresh",["0"])[0]=="1"))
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
        if parsed.path not in ("/api/command", "/api/favorite", "/api/unlock", "/api/lock", "/api/alarms"):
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
            if parsed.path == "/api/alarms":
                if not app.scheduler:
                    raise Failure("Wekkerplanner niet beschikbaar.")
                self.js(app.scheduler.edit(app, data))
            elif parsed.path == "/api/favorite":
                self.js({"favorite":app.catalog.favorite(data.get("uri"), data.get("save"))})
            else:
                if app.scheduler:
                    with app.command_lock:
                        app.command(data.get("command"), data.get("playlist"), data.get("value"), data.get("uri"))
                        app.scheduler.manual_control(app, data.get("command"))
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
    verified = False
    for key in ("player", "spotify_player"):
        try:
            state = app.state(c[key])
        except EntityNotFound as e:
            # Entity IDs can change when a HA integration is reconfigured.
            # Do not let a missing default-profile entity prevent all the
            # other profiles from starting with a previously saved token.
            if persist:
                raise
            print("Waarschuwing:", str(e), "- controleer de profielinstellingen.", flush=True)
        else:
            verified = True
            print(c[key], ":", state.get("state"))
    if not verified:
        # Both configured IDs may be stale. Independently validate the
        # authenticated HA API before allowing the server to start.
        result = app.request("/api/")
        if not isinstance(result, dict) or result.get("message") != "API running.":
            raise Failure("Home Assistant API niet bevestigd.")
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
    settings = sub.add_parser("schedule-settings", help="Beheer stille uren (lokaal of via Manager)")
    settings.add_argument("operation", choices=("get", "set"))
    admin = sub.add_parser("profile-settings", help="Profielen beheren (administrator)")
    admin.add_argument("operation", choices=("get", "set"))
    sub.add_parser("admin-entities")
    sub.add_parser("admin-spotify")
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
        if args.action == "admin-entities":
            print(json.dumps(admin_entities(c)))
            return
        if args.action == "admin-spotify":
            import sys
            print(json.dumps(admin_spotify(c,json.loads(sys.stdin.read(10000)))))
            return
        if args.action == "profile-settings":
            import sys
            payload = json.loads(sys.stdin.read(32000)) if args.operation == "set" else None
            if args.operation == "set" and not isinstance(payload, dict):
                raise Failure("Ongeldige profielactie.")
            print(json.dumps(admin_profiles(c, payload)))
            return
        if args.action == "schedule-settings":
            import sys
            if args.operation == "set":
                supplied = json.loads(sys.stdin.read(65536))
                validated = schedule_settings(profiles, supplied)
                write_private_json(SCHEDULE_FILE, validated)
            else:
                validated = schedule_settings(profiles)
            print(json.dumps({"settings": validated, "profiles": [
                {"id": pid, "name": pc["profile_name"], "pin": bool(pc.get("pin_hash"))}
                for pid, pc in profiles.items()], "speakers": sorted({out["player"]: out["name"] for pc in profiles.values() for out in outputs(pc).values()}.items())}))
            return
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
            base.c["speaker_id"] = "default"
            server.outputs[key]={"default":base}
            for oid, speaker in outputs(base.c).items():
                if oid=="default": continue
                pc=dict(base.c,player=speaker["player"],spotify_source=speaker["spotify_source"],speaker_id=oid)
                other=App(pc,app.token)
                other.command_lock=app.command_lock
                other.catalog=base.catalog
                server.outputs[key][oid]=other
        # No alarms are replayed on startup. The independent worker only
        # claims future scheduled occurrences once, and never starts in quiet hours.
        scheduler = AlarmScheduler(profiles, server.outputs)
        for choices in server.outputs.values():
            for other in choices.values():
                other.scheduler = scheduler
        worker = threading.Thread(target=scheduler.loop, daemon=True)
        worker.start()
        print("PaperPanel Music " + VERSION + " op poort " + str(c["port"]), flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass
        finally:
            scheduler.stop_event.set()
            server.server_close()
    except (Failure, SpotifyFailure, OSError, KeyError, ValueError) as e:
        parser.exit(1, str(e) + "\n")

if __name__ == "__main__":
    main()
