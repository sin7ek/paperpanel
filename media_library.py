"""HA Spotify library import and optional direct Spotify search/favorites."""
from collections import OrderedDict
import hashlib
import threading
import time
from urllib.parse import urlparse
from urllib.request import Request
from spotify_api import SpotifyClient, SpotifyFailure, uri, OPENER

CATEGORIES = {
    "playlists": ("current_user_playlists", "playlists"),
    "artists": ("current_user_followed_artists", "artists"),
    "tracks": ("current_user_saved_tracks", "liked songs"),
    "albums": ("current_user_saved_albums", "albums"),
}
IMAGE_MIMES = {"image/png", "image/jpeg", "image/gif"}

class Catalog:
    def __init__(self, app, token_path):
        self.app = app
        self.spotify = SpotifyClient(token_path)
        self.lock = threading.RLock()
        self.cache = {}
        self.images = OrderedDict()
        self.image_cache = OrderedDict()
        self.known = OrderedDict()

    def cover(self, source):
        if not isinstance(source, str):
            return None
        parsed = urlparse(source)
        host = parsed.hostname or ""
        if parsed.scheme != "https" or parsed.username or parsed.password or not (host.endswith(".scdn.co") or host.endswith(".spotifycdn.com")):
            return None
        key = hashlib.sha256(source.encode()).hexdigest()[:24]
        with self.lock:
            self.images[key] = source
            self.images.move_to_end(key)
            while len(self.images) > 1024:
                self.images.popitem(last=False)
        return "/media-cover/" + key

    def get_cover(self, key):
        with self.lock:
            if key in self.image_cache:
                self.image_cache.move_to_end(key)
                return self.image_cache[key]
            url = self.images.get(key)
        if not url:
            raise SpotifyFailure("Afbeelding onbekend.")
        try:
            with OPENER.open(Request(url,headers={"User-Agent":"PaperPanel/0.2"}),timeout=7) as res:
                mime = res.headers.get_content_type()
                blob = res.read(1_500_001)
            if mime not in IMAGE_MIMES or len(blob) > 1_500_000:
                raise SpotifyFailure("Afbeeldingsformaat niet ondersteund.")
        except OSError:
            raise SpotifyFailure("Afbeelding niet beschikbaar.") from None
        with self.lock:
            self.image_cache[key] = (mime,blob)
            while len(self.image_cache) > 32:
                self.image_cache.popitem(last=False)
        return mime,blob

    def remember(self, items):
        with self.lock:
            for item in items:
                self.known[item["uri"]] = item
                self.known.move_to_end(item["uri"])
            while len(self.known)>1500:
                self.known.popitem(last=False)

    def is_playable(self, target):
        with self.lock:
            return bool(self.known.get(target,{}).get("playable"))

    def manual(self):
        items=[]
        for p in self.app.public_config()["playlists"]:
            items.append({"uri":"spotify:playlist:"+p["id"],"title":p["title"],"kind":"playlist","cover":p["cover"],"playable":True})
        return items

    def ha_browse(self, category):
        entity = self.app.c["spotify_player"]
        def browse(**kwargs):
            result=self.app.request("/api/services/media_player/browse_media?return_response",dict(entity_id=entity,**kwargs))
            try:
                return result["service_response"][entity]
            except (TypeError,KeyError):
                raise SpotifyFailure("HA gaf geen mediabibliotheek terug.") from None
        root=browse()
        key,title=CATEGORIES[category]
        node=next((x for x in root.get("children",[]) if x.get("media_content_id")==key or str(x.get("media_content_id","")).endswith("/"+key) or str(x.get("title","")).lower()==title),None)
        if node is None:
            raise SpotifyFailure("Spotify-categorie niet gevonden in HA: "+category)
        tree=browse(media_content_id=node["media_content_id"],media_content_type=node["media_content_type"])
        items=[]
        for x in tree.get("children",[]):
            target=uri(x.get("media_content_id"))
            if not target:
                continue
            kind=target.split(":")[1]
            items.append({"uri":target,"title":x.get("title") or "Naamloos","kind":kind,
                          "cover":self.cover(x.get("thumbnail")),"playable":bool(x.get("can_play",True))})
        return items[:500]

    def library(self, category, refresh=False):
        if category not in CATEGORIES:
            raise SpotifyFailure("Onbekende bibliotheekcategorie.")
        with self.lock:
            cached=self.cache.get(category)
        if not refresh and cached and time.monotonic()-cached[0]<120:
            return cached[1]
        selected=self.manual() if category=="playlists" else []
        warning=None
        if category!="playlists" or self.app.c.get("auto_playlists",True):
            try:
                imported=self.ha_browse(category)
                seen={x["uri"] for x in selected}
                selected.extend(x for x in imported if x["uri"] not in seen)
            except Exception as e:
                # The manually curated list stays usable when HA browse is unavailable.
                warning="Bibliotheek van Home Assistant niet beschikbaar: "+str(e)
        if self.spotify.linked:
            try:
                favorites=self.spotify.contains([x["uri"] for x in selected])
                for x in selected:
                    x["favorite"]=favorites.get(x["uri"])
            except SpotifyFailure:
                warning=warning or "Favorietstatus kon niet worden opgehaald."
        result={"items":selected,"warning":warning}
        self.remember(selected)
        with self.lock:
            self.cache[category]=(time.monotonic(),result)
        return result

    def search(self, query, kind, offset=0):
        payload=self.spotify.search(query,kind,offset)
        items=[]
        for x in payload.get("items",[]):
            if not isinstance(x,dict):
                continue
            target=uri(x.get("uri"))
            if not target or target.split(":")[1]!=kind:
                continue
            if kind=="track" and x.get("explicit") and not self.app.c.get("allow_explicit",False):
                continue
            images=x.get("images") or (x.get("album") or {}).get("images") or []
            artist=", ".join(str(a.get("name","")) for a in (x.get("artists") or []) if isinstance(a,dict))
            items.append({"uri":target,"kind":kind,"title":x.get("name") or "Naamloos",
                          "subtitle":artist,"cover":self.cover(images[0].get("url")) if images and isinstance(images[0],dict) else None,
                          "playable":x.get("is_playable") is not False})
        warning=None
        try:
            favorites=self.spotify.contains([x["uri"] for x in items])
            for x in items:
                x["favorite"]=favorites.get(x["uri"])
        except SpotifyFailure:
            warning="Favorietstatus kon niet worden opgehaald."
        self.remember(items)
        return {"items":items,"next":bool(payload.get("next")) and offset<100,"warning":warning}

    def favorite(self,target,save):
        result=self.spotify.favorite(target,save)
        with self.lock:
            self.cache.clear()
            if target in self.known:
                self.known[target]["favorite"]=result
        return result
