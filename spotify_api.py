"""Small Spotify Web API client, PKCE authorization, refresh and rate-limit handling."""
import base64
import hashlib
import json
import os
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlencode, urlparse
from urllib.request import Request, build_opener, HTTPRedirectHandler
from urllib.error import HTTPError

REDIRECT = "http://127.0.0.1:8766/callback"
SCOPES = "user-library-read user-library-modify user-follow-read user-follow-modify playlist-read-private playlist-read-collaborative playlist-modify-public user-read-private"
URI_RE = re.compile(r"^spotify:(track|artist|playlist|album):([A-Za-z0-9]{22})$")


class SpotifyFailure(Exception):
    pass


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


OPENER = build_opener(NoRedirect())


def uri(value):
    if not isinstance(value, str):
        return None
    if value.startswith("https://open.spotify.com/"):
        parts = urlparse(value).path.strip("/").split("/")
        if len(parts) >= 2:
            value = "spotify:" + parts[-2] + ":" + parts[-1]
    return value if URI_RE.fullmatch(value) else None


def token_request(fields):
    request = Request("https://accounts.spotify.com/api/token", data=urlencode(fields).encode(),
                      headers={"Content-Type": "application/x-www-form-urlencoded"})
    try:
        with OPENER.open(request, timeout=12) as res:
            return json.loads(res.read(200000))
    except HTTPError as e:
        raise SpotifyFailure("Spotify-autorisatie mislukt (HTTP %s). Controleer client-ID, redirect en account." % e.code) from None
    except (OSError, ValueError):
        raise SpotifyFailure("Spotify-autorisatie niet bereikbaar.") from None


def write_token(path, data):
    path = Path(path)
    temp = path.with_suffix(".tmp")
    fd = os.open(temp, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w") as f:
            fd = None
            json.dump(data, f)
        os.replace(temp, path)
    finally:
        if fd is not None:
            os.close(fd)


class SpotifyClient:
    def __init__(self, path, initial=None):
        self.path = Path(path)
        self.lock = threading.RLock()
        self.blocked_until = 0.0
        self.data = initial
        if initial is None and self.path.exists():
            try:
                self.data = json.loads(self.path.read_text())
                if not all(self.data.get(k) for k in ("client_id", "refresh_token")):
                    self.data = None
            except (OSError, ValueError, AttributeError):
                self.data = None

    @property
    def linked(self):
        return isinstance(self.data, dict) and bool(self.data.get("refresh_token"))

    def access_token(self, force=False):
        with self.lock:
            if not self.linked:
                raise SpotifyFailure("Koppel eerst Spotify via spotify-login op de NUC.")
            if not force and self.data.get("expires_at", 0) > time.time() + 60 and self.data.get("access_token"):
                return self.data["access_token"]
            fresh = token_request({"grant_type": "refresh_token", "refresh_token": self.data["refresh_token"],
                                   "client_id": self.data["client_id"]})
            self.data.update(fresh)
            self.data["expires_at"] = time.time() + int(fresh.get("expires_in", 3600))
            write_token(self.path, self.data)
            return self.data["access_token"]

    def request(self, method, path, params=None, retry=True):
        if not path.startswith("/") or path.startswith("//"):
            raise SpotifyFailure("Ongeldig Spotify API-pad.")
        with self.lock:
            if time.monotonic() < self.blocked_until:
                raise SpotifyFailure("Spotify vraagt even te wachten. Probeer straks opnieuw.")
            token = self.access_token()
        url = "https://api.spotify.com/v1" + path + ("?" + urlencode(params) if params else "")
        req = Request(url, method=method, headers={"Authorization": "Bearer " + token})
        try:
            with OPENER.open(req, timeout=10) as response:
                raw = response.read(2_000_001)
                return json.loads(raw) if raw else {}
        except HTTPError as e:
            if e.code == 401 and retry:
                self.access_token(force=True)
                return self.request(method, path, params, False)
            if e.code == 429:
                try:
                    wait = max(1, min(3600, int(e.headers.get("Retry-After", "30"))))
                except (TypeError, ValueError):
                    wait = 30
                with self.lock:
                    self.blocked_until = time.monotonic() + wait
                raise SpotifyFailure("Spotify API-limiet bereikt. Probeer later opnieuw.") from None
            raise SpotifyFailure("Spotify Web API: HTTP " + str(e.code)) from None
        except (OSError, ValueError):
            raise SpotifyFailure("Spotify Web API niet bereikbaar.") from None

    def search(self, query, kind, offset=0):
        if kind not in ("track", "artist", "playlist", "album"):
            raise SpotifyFailure("Onbekend zoektype.")
        if not isinstance(query, str) or not 1 <= len(query.strip()) <= 120:
            raise SpotifyFailure("Vul een zoekterm van 1–120 tekens in.")
        if type(offset) is not int or not 0 <= offset <= 100:
            raise SpotifyFailure("Ongeldige zoekpagina.")
        result = self.request("GET", "/search", {"q": query.strip(), "type": kind, "limit": 10, "offset": offset})
        return result.get(kind + "s", {})

    def contains(self, uris):
        if not uris:
            return {}
        if any(not uri(x) or uri(x) != x for x in uris):
            raise SpotifyFailure("Ongeldige Spotify-URI.")
        results = {}
        for start in range(0, len(uris), 40):
            batch = uris[start:start+40]
            states = self.request("GET", "/me/library/contains", {"uris": ",".join(batch)})
            if not isinstance(states, list) or len(states) != len(batch):
                raise SpotifyFailure("Spotify gaf onverwachte favorietgegevens terug.")
            results.update(zip(batch, map(bool, states)))
        return results

    def favorite(self, target, save):
        if not uri(target) or uri(target) != target or type(save) is not bool:
            raise SpotifyFailure("Ongeldige favoriet.")
        self.request("PUT" if save else "DELETE", "/me/library", {"uris": target})
        return save


def begin_authorization(client_id):
    """PKCE flow; private verifier stays on the server."""
    if not isinstance(client_id, str) or not re.fullmatch(r"[a-fA-F0-9]{32}", client_id.strip()):
        raise SpotifyFailure("Ongeldige Spotify Client ID (32 hextekens).")
    client_id = client_id.strip()
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    nonce = secrets.token_urlsafe(24)
    params = {"client_id":client_id,"response_type":"code","redirect_uri":REDIRECT,
              "code_challenge_method":"S256","code_challenge":challenge,"state":nonce,
              "scope":SCOPES,"show_dialog":"true"}
    return {"client_id":client_id, "verifier":verifier, "state":nonce,
            "expires":time.time()+600}, "https://accounts.spotify.com/authorize?" + urlencode(params)


def complete_authorization(flow, callback, path):
    if not isinstance(callback, str) or len(callback) > 4096 or flow["expires"] < time.time():
        raise SpotifyFailure("Autorisatie verlopen of ongeldige callback.")
    p = urlparse(callback.strip())
    if p.scheme != "http" or p.netloc != "127.0.0.1:8766" or p.path != "/callback" or p.fragment:
        raise SpotifyFailure("Plak de volledige redirect-URL.")
    q = parse_qs(p.query)
    states, codes = q.get("state", []), q.get("code", [])
    if len(states) != 1 or not secrets.compare_digest(states[0], flow["state"]) or len(codes) != 1 or q.get("error"):
        raise SpotifyFailure("Spotify-autorisatie ongeldig of geweigerd.")
    data = token_request({"grant_type":"authorization_code","code":codes[0],"redirect_uri":REDIRECT,
                          "client_id":flow["client_id"],"code_verifier":flow["verifier"]})
    data.update(client_id=flow["client_id"],expires_at=time.time()+int(data.get("expires_in",3600)))
    if not data.get("refresh_token") or not data.get("access_token") or data["expires_at"] <= time.time()+60:
        raise SpotifyFailure("Spotify heeft geen geldig token geleverd.")
    # Use a nonpersistent client until the administrator confirms the identity.
    client = SpotifyClient(path, initial=data)
    profile = client.request("GET", "/me", retry=False)
    ident = profile.get("account_id") or profile.get("id")
    if not isinstance(ident, str) or not ident:
        raise SpotifyFailure("Spotify-accountidentiteit ontbreekt.")
    label = profile.get("display_name") or profile.get("id") or ident
    data["account"] = {"id":ident[:200], "name":str(label)[:200]}
    return data


def login(path, client_id):
    client_id = client_id.strip()
    if not re.fullmatch(r"[a-fA-F0-9]{32}", client_id):
        raise SpotifyFailure("Ongeldige Spotify Client ID (32 hextekens).")
    verifier = secrets.token_urlsafe(64)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    nonce = secrets.token_urlsafe(24)
    params = {"client_id":client_id,"response_type":"code","redirect_uri":REDIRECT,
              "code_challenge_method":"S256","code_challenge":challenge,"state":nonce,
              "scope":SCOPES,"show_dialog":"true"}
    result = {}
    class Callback(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass
        def do_GET(self):
            p = urlparse(self.path)
            q = parse_qs(p.query)
            if p.path != "/callback" or q.get("state", [None])[0] != nonce:
                self.send_error(400)
                return
            result["code"] = q.get("code", [None])[0]
            result["error"] = q.get("error", [None])[0]
            body = b"<html><body>PaperPanel: terug naar de SSH-terminal.</body></html>"
            self.send_response(200);self.send_header("Content-Type","text/html");self.send_header("Content-Length",str(len(body)));self.end_headers();self.wfile.write(body)
    print("Open deze URL op Windows (met de SSH-portforward actief):", flush=True)
    print("https://accounts.spotify.com/authorize?" + urlencode(params), flush=True)
    try:
        with HTTPServer(("127.0.0.1",8766),Callback) as server:
            server.timeout = 1
            deadline=time.monotonic()+300
            while not result and time.monotonic()<deadline:
                server.handle_request()
    except OSError:
        raise SpotifyFailure("Callbackpoort 8766 is niet beschikbaar.") from None
    if not result.get("code"):
        raise SpotifyFailure("Spotify-autorisatie geweigerd of verlopen. Start opnieuw.")
    data = token_request({"grant_type":"authorization_code","code":result["code"],"redirect_uri":REDIRECT,
                          "client_id":client_id,"code_verifier":verifier})
    data.update(client_id=client_id,expires_at=time.time()+int(data.get("expires_in",3600)))
    if not data.get("refresh_token"):
        raise SpotifyFailure("Spotify heeft geen refresh token geleverd.")
    profile=SpotifyClient(path,initial=data).request("GET","/me")
    label=profile.get("display_name") or profile.get("id") or "onbekend"
    data["account"] = {"id":str(profile.get("account_id") or profile.get("id") or ""), "name":str(label)}
    print("Gekoppeld Spotify-account:", label)
    if input("Klopt dit account? Enter = bevestigen, n = afbreken: ").strip().lower() not in ("", "ja"):
        raise SpotifyFailure("Koppeling niet opgeslagen.")
    write_token(path,data)
    print("Spotify-koppeling opgeslagen. Start PaperPanel opnieuw.")
