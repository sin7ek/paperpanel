#!/usr/bin/env python3
"""PaperPanel Admin: ingress-only UI, no shell, no HA or Supervisor permissions."""
import hashlib
import hmac
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import ipaddress
import json
from pathlib import Path
import re
import secrets
import ssl
import threading
import time
from urllib.parse import urlsplit

VERSION = "0.1.2"
INGRESS_IP = "172.30.32.2"
ROOT = Path(__file__).resolve().parent
LIMIT = 64_000
READ_LIMIT = 512_000
SESSION_IDLE = 1800
SESSION_LIFETIME = 28800
FILES = {"/": ("index.html", "text/html; charset=utf-8"),
         "/index.html": ("index.html", "text/html; charset=utf-8"),
         "/app.js": ("app.js", "text/javascript; charset=utf-8"),
         "/style.css": ("style.css", "text/css; charset=utf-8")}
READ_ENDPOINTS = {"/api/status": "/v1/status", "/api/profiles": "/v1/profiles",
                  "/api/schedules": "/v1/schedules", "/api/alarms": "/v1/alarms", "/api/entities": "/v1/entities"}
WRITE_ENDPOINTS = {"/api/action": "/v1/action", "/api/profiles": "/v1/profiles",
                   "/api/schedules": "/v1/schedules", "/api/spotify": "/v1/spotify"}


class ApiError(Exception):
    def __init__(self, message, code=400):
        super().__init__(message)
        self.code = code


class Settings:
    def __init__(self, raw):
        try:
            self.host = str(ipaddress.IPv4Address(raw["manager_host"]))
            self.port = int(raw["manager_port"])
            self.music_port = int(raw.get("music_port", 8765))
            self.token = raw["manager_token"].strip()
            self.fingerprint = bytes.fromhex(raw["manager_fingerprint"].replace(":", "").strip())
            self.password = raw["admin_password"]
            if not all(1 <= i <= 65535 for i in (self.port, self.music_port)):
                raise ValueError()
            if len(self.fingerprint) != 32 or not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", self.token):
                raise ValueError()
            if not 12 <= len(self.password) <= 256:
                raise ValueError()
        except (ValueError, KeyError, TypeError, AttributeError):
            raise ApiError("Vul in de HA-appconfiguratie het Manager-adres, token, SHA-256-vingerafdruk en een apart beheerderswachtwoord (minimaal 12 tekens) in. Herstart daarna de app.", 503) from None

    @property
    def music_url(self):
        return "http://%s:%d/" % (self.host, self.music_port)


class ManagerClient:
    def __init__(self, settings):
        self.settings = settings

    def request(self, method, path, body=None):
        if (method == "GET" and path not in READ_ENDPOINTS.values()) or (method == "POST" and path not in WRITE_ENDPOINTS.values()) or method not in ("GET", "POST"):
            raise ApiError("Onbekend Manager-eindpunt.", 404)
        cfg = self.settings
        # The certificate is self-signed. Compare its entire SHA-256 digest
        # BEFORE sending any HTTP request, especially the bearer credential.
        # No certificate trust bypass is permitted after this explicit pin.
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        context.check_hostname = False
        context.verify_mode = ssl.CERT_NONE
        context.minimum_version = ssl.TLSVersion.TLSv1_2
        conn = http.client.HTTPSConnection(cfg.host, cfg.port, context=context, timeout=35)
        try:
            conn.connect()
            peer = conn.sock.getpeercert(binary_form=True)
            if not peer or not hmac.compare_digest(hashlib.sha256(peer).digest(), cfg.fingerprint):
                raise ApiError("TLS-vingerafdruk van Manager komt niet overeen. Controleer de lokale gegevens.", 502)
            headers = {"Authorization": "Bearer " + cfg.token, "Accept": "application/json",
                       "Connection": "close"}
            payload = None
            if body is not None:
                payload = json.dumps(body, ensure_ascii=False).encode()
                if len(payload) > 32000:
                    raise ApiError("Instellingen zijn te groot.")
                headers["Content-Type"] = "application/json"
            conn.request(method, path, body=payload, headers=headers)
            response = conn.getresponse()
            data = response.read(READ_LIMIT + 1)
            if len(data) > READ_LIMIT:
                raise ApiError("Manager-antwoord is te groot.", 502)
            if response.status not in (200, 202):
                safe = {401: "Manager-token geweigerd.", 403: "Manager weigert dit HA-bronadres.",
                        404: "Deze Manager-versie ondersteunt dit onderdeel nog niet.",
                        409: "Manager voert al een andere taak uit. Probeer straks opnieuw."}
                # Manager error bodies can include diagnostics. Don't forward them
                # blindly. Only known generic texts reach the browser.
                raise ApiError(safe.get(response.status, "Manager heeft de aanvraag geweigerd. Controleer instellingen, bestaande wekkers of lopende taken."), 404 if response.status == 404 else 409 if response.status == 409 else 502)
            if response.headers.get_content_type() != "application/json":
                raise ApiError("Manager gaf geen JSON-antwoord.", 502)
            result = json.loads(data)
            if not isinstance(result, dict):
                raise ApiError("Onverwacht Manager-antwoord.", 502)
            return result
        except ApiError:
            raise
        except (OSError, ValueError, http.client.HTTPException):
            raise ApiError("Manager niet bereikbaar. Controleer het IP-adres, de poort, TLS-vingerafdruk en de toegestane HA-bron-IP.", 502) from None
        finally:
            conn.close()


class Sessions:
    def __init__(self, clock=time.monotonic):
        self.clock = clock
        self.lock = threading.Lock()
        self.tokens = {}
        self.failed = []

    def login(self, supplied, expected):
        if not isinstance(supplied, str) or len(supplied) > 256:
            raise ApiError("Ongeldig wachtwoord.", 401)
        with self.lock:
            now = self.clock()
            self.failed = [t for t in self.failed if now - t < 60]
            if len(self.failed) >= 5:
                raise ApiError("Te veel pogingen. Wacht 60 seconden.", 429)
            if not hmac.compare_digest(supplied.encode("utf-8"), expected.encode("utf-8")):
                self.failed.append(now)
                raise ApiError("Ongeldig beheerderswachtwoord.", 401)
            self.failed.clear()
            self.tokens = {k:v for k,v in self.tokens.items() if v[0] > now and v[1] > now}
            if len(self.tokens) >= 64:
                self.tokens.pop(next(iter(self.tokens)))
            token = secrets.token_urlsafe(32)
            self.tokens[token] = (now + SESSION_LIFETIME, now + SESSION_IDLE)
            return token

    def require(self, token, touch=True):
        if not isinstance(token, str) or len(token) != 43:
            raise ApiError("Ontgrendel de beheerapp.", 401)
        with self.lock:
            now = self.clock()
            entry = self.tokens.get(token)
            if not entry or min(entry) <= now:
                self.tokens.pop(token, None)
                raise ApiError("Sessie verlopen. Ontgrendel opnieuw.", 401)
            if touch:
                self.tokens[token] = (entry[0], now + SESSION_IDLE)

    def logout(self, token):
        with self.lock:
            self.tokens.pop(token, None)


def valid_action(data):
    action = data.get("action")
    if action not in ("check", "start", "stop", "restart", "update"):
        raise ApiError("Onbekende actie.")
    if action == "update":
        if set(data) != {"action", "version"} or not isinstance(data["version"], str) or not re.fullmatch(r"\d+\.\d+\.\d+", data["version"]):
            raise ApiError("Kies een geldige stabiele Music-versie.")
    elif set(data) != {"action"}:
        raise ApiError("Ongeldige actie.")


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def __init__(self, address, settings=None, error=None, ingress_ip=INGRESS_IP, client=None):
        self.settings = settings
        self.setup_error = error
        self.ingress_ip = ingress_ip
        self.sessions = Sessions()
        self.manager = client or (ManagerClient(settings) if settings else None)
        super().__init__(address, Handler)


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        # No request paths, tokens, credentials or user inputs in app logs.
        pass

    def output(self, data, content_type, status=200):
        self.send_response(status)
        self.send_header("Content-Type", content_type)
        self.send_header("Content-Length", str(len(data)))
        self.send_header("Cache-Control", "no-store")
        self.send_header("X-Content-Type-Options", "nosniff")
        self.send_header("Referrer-Policy", "no-referrer")
        self.send_header("Content-Security-Policy", "default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self'; connect-src 'self'; object-src 'none'; base-uri 'none'; form-action 'self'; frame-ancestors 'self'")
        self.end_headers()
        self.wfile.write(data)

    def reply(self, body, status=200):
        self.output(json.dumps(body, ensure_ascii=False).encode(), "application/json; charset=utf-8", status)

    def ingress(self):
        if self.client_address[0] != self.server.ingress_ip:
            raise ApiError("Alleen toegankelijk via Home Assistant Ingress.", 403)

    def require_api(self):
        # Both a custom request header and session header are needed. No CORS
        # headers are emitted, so off-origin forms cannot perform any action.
        if self.headers.get("X-PaperPanel-Admin") != "1":
            raise ApiError("Ongeldige aanvraag.", 403)
        if self.server.setup_error or self.server.settings is None:
            raise ApiError(self.server.setup_error or "Configureer de app in Home Assistant.", 503)

    def session(self, touch=True):
        token = self.headers.get("X-PaperPanel-Session")
        self.server.sessions.require(token, touch=touch)
        return token

    def read_body(self):
        if self.headers.get_content_type() != "application/json" or self.headers.get("Transfer-Encoding"):
            raise ApiError("JSON vereist.")
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= LIMIT:
                raise ValueError()
            self.connection.settimeout(15)
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError()
            return data
        except (ValueError, OSError):
            raise ApiError("Ongeldige aanvraag.") from None

    def do_GET(self):
        try:
            self.ingress()
            path = urlsplit(self.path).path
            if path in FILES:
                name, mime = FILES[path]
                self.output((ROOT / "static" / name).read_bytes(), mime)
            elif path == "/api/setup":
                self.require_api()
                self.reply({"version": VERSION, "ready": True})
            elif path == "/api/info":
                self.require_api()
                self.session()
                self.reply({"version": VERSION, "music_url": self.server.settings.music_url})
            elif path in READ_ENDPOINTS:
                self.require_api()
                # Background status polling must not keep an unattended admin
                # session unlocked forever.
                self.session(touch=path != "/api/status")
                self.reply(self.server.manager.request("GET", READ_ENDPOINTS[path]))
            else:
                raise ApiError("Niet gevonden.", 404)
        except ApiError as exc:
            self.reply({"error": str(exc)}, exc.code)

    def do_POST(self):
        try:
            self.ingress()
            self.require_api()
            path = urlsplit(self.path).path
            data = self.read_body()
            if path == "/api/login":
                if set(data) != {"password"}:
                    raise ApiError("Ongeldige aanmelding.")
                token = self.server.sessions.login(data["password"], self.server.settings.password)
                self.reply({"session": token})
                return
            token = self.session()
            if path == "/api/logout":
                self.server.sessions.logout(token)
                self.reply({"ok": True})
            elif path in WRITE_ENDPOINTS:
                if path == "/api/action":
                    valid_action(data)
                self.reply(self.server.manager.request("POST", WRITE_ENDPOINTS[path], data))
            else:
                raise ApiError("Niet gevonden.", 404)
        except ApiError as exc:
            self.reply({"error": str(exc)}, exc.code)


def main():
    settings = None
    error = None
    try:
        settings = Settings(json.loads(Path("/data/options.json").read_text()))
    except (ApiError, OSError, ValueError) as exc:
        error = str(exc) if isinstance(exc, ApiError) else "Appconfiguratie ontbreekt of is ongeldig."
    print("PaperPanel Admin", VERSION, "- ingress only; " + ("ready" if settings else "configuration required"), flush=True)
    with Server(("0.0.0.0", 8099), settings=settings, error=error) as server:
        server.serve_forever()


if __name__ == "__main__":
    main()
