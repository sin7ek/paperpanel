#!/usr/bin/env python3
"""Independent, TLS-only PaperPanel user-service manager."""
import argparse
import ast
from collections import deque
import hashlib
import hmac
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import ipaddress
import json
import os
from pathlib import Path
import re
import secrets
import ssl
import stat
import subprocess
import sys
import tempfile
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import build_opener, HTTPRedirectHandler, Request, ProxyHandler
import uuid
import zipfile

VERSION = "0.1.4"
REPO = "sin7ek/paperpanel"
RELEASE_URL = "https://api.github.com/repos/" + REPO + "/releases/latest"
ASSET = "paperpanel-music.zip"
FILES = ("paperpanel.py", "index.html", "media_library.py", "spotify_api.py")
UNIT = "paperpanel-music.service"
MAX_BYTES = 2 * 1024 * 1024
SEMVER = re.compile(r"^v?(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$")
BASE = Path(__file__).resolve().parent


class ManagerError(Exception):
    pass


def version_tuple(value):
    match = SEMVER.fullmatch(value or "")
    if not match:
        raise ManagerError("Unsupported version")
    return tuple(map(int, match.groups()))


def source_version(data):
    parsed = ast.parse(data)
    for node in parsed.body:
        if isinstance(node, ast.Assign) and any(isinstance(t, ast.Name) and t.id == "VERSION" for t in node.targets):
            result = ast.literal_eval(node.value)
            version_tuple(result)
            return result
    raise ManagerError("Music version missing")


def atomic_write(path, data):
    # File mode 0600; never replace config or tokens as part of a code update.
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as handle:
        temp = Path(handle.name)
        try:
            handle.write(data)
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


class GitHubRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        parsed = urlsplit(newurl)
        if parsed.scheme != "https" or parsed.hostname not in (
            "github.com", "api.github.com", "release-assets.githubusercontent.com", "objects.githubusercontent.com"
        ) or parsed.username or parsed.password or parsed.port not in (None, 443):
            raise ManagerError("Unexpected release redirect")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


OPENER = build_opener(ProxyHandler({}), GitHubRedirect())


def download(url, limit=MAX_BYTES):
    with OPENER.open(Request(url, headers={"User-Agent": "PaperPanel-Manager", "Accept": "application/vnd.github+json"}), timeout=20) as response:
        data = response.read(limit + 1)
        if len(data) > limit:
            raise ManagerError("Release too large")
        return data


def latest_release():
    try:
        release = json.loads(download(RELEASE_URL))
    except HTTPError as exc:
        if exc.code == 404:
            return None
        raise ManagerError("GitHub release check failed") from None
    if release.get("draft") or release.get("prerelease"):
        return None
    tag = release.get("tag_name", "")
    version = ".".join(map(str, version_tuple(tag)))
    expected = "https://github.com/" + REPO + "/releases/download/" + tag + "/" + ASSET
    for asset in release.get("assets", []):
        digest = asset.get("digest") or ""
        if asset.get("name") == ASSET and asset.get("browser_download_url") == expected:
            if not re.fullmatch(r"sha256:[0-9a-f]{64}", digest) or not 0 < asset.get("size", 0) <= MAX_BYTES:
                raise ManagerError("Release missing valid SHA-256 digest or size")
            return {"version": version, "url": expected, "digest": digest[7:],
                    "size": asset["size"], "notes": str(release.get("body") or "")[:4000]}
    raise ManagerError("Release asset missing")


def unpack_release(data, release):
    if len(data) != release["size"] or not hmac.compare_digest(hashlib.sha256(data).hexdigest(), release["digest"]):
        raise ManagerError("Release checksum mismatch")
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        infos = archive.infolist()
        if len(infos) != len(FILES) or {i.filename for i in infos} != set(FILES):
            raise ManagerError("Unexpected release files")
        if sum(i.file_size for i in infos) > MAX_BYTES or any(
            i.is_dir() or (i.external_attr >> 16) & 0o170000 not in (0, 0o100000) for i in infos
        ):
            raise ManagerError("Invalid archive entries")
        contents = {i.filename: archive.read(i) for i in infos}
    for name in FILES:
        if name.endswith(".py"):
            compile(contents[name], name, "exec")
    if source_version(contents["paperpanel.py"]) != release["version"]:
        raise ManagerError("Release version mismatch")
    if b"<html" not in contents["index.html"].lower():
        raise ManagerError("Invalid frontend")
    return contents


def systemctl(*args):
    # Never accept a command or unit name from a remote client.
    return subprocess.run(["systemctl", "--user", *args, UNIT], check=False,
                          stdin=subprocess.DEVNULL, capture_output=True, timeout=30, text=True)


class Manager:
    def __init__(self, base, music, ident):
        self.base, self.music, self.ident = Path(base), Path(music), ident
        self.backup = self.base / "rollback"
        self.pending = self.base / "update-pending"
        self.lock = threading.Lock()
        self.meta_lock = threading.Lock()
        self.job = {"id": None, "state": "idle", "action": None, "message": "Ready"}
        self.events = deque(maxlen=12)
        self.release = None
        self.checked = None
        self.release_error = None

    def schedules(self, settings=None):
        # The music CLI owns the validation schema. Fixed executable, fixed
        # operation, no shell and no token/config content sent to HA.
        if self.pending.exists() or not self.lock.acquire(blocking=False):
            raise ManagerError("Another manager operation is running")
        try:
            completed = subprocess.run(
                [sys.executable, str(self.music / "paperpanel.py"), "schedule-settings",
                 "get" if settings is None else "set"],
                cwd=self.music, input=None if settings is None else json.dumps(settings),
                capture_output=True, text=True, timeout=15, check=False,
            )
            if completed.returncode:
                raise ManagerError("Music scheduler rejected settings or is not updated yet")
            result = json.loads(completed.stdout)
            if not isinstance(result, dict) or set(result) != {"settings", "profiles", "speakers"}:
                raise ManagerError("Unexpected scheduler response")
            return result
        except (OSError, ValueError, subprocess.TimeoutExpired):
            raise ManagerError("Music scheduler unavailable") from None
        finally:
            self.lock.release()

    def profiles(self, settings=None):
        if self.pending.exists() or not self.lock.acquire(blocking=False):
            raise ManagerError("Another manager operation is running")
        try:
            completed = subprocess.run(
                [sys.executable, str(self.music / "paperpanel.py"), "profile-settings", "get" if settings is None else "set"],
                cwd=self.music, input=None if settings is None else json.dumps(settings),
                capture_output=True, text=True, timeout=15, check=False,
            )
            if completed.returncode:
                raise ManagerError("Profile settings rejected; verify values, alarms and quiet-hour rules")
            result = json.loads(completed.stdout)
            if not isinstance(result, dict) or set(result) != {"profiles"}:
                raise ManagerError("Unexpected profile response")
            return result
        except (OSError, ValueError, subprocess.TimeoutExpired):
            raise ManagerError("Profile manager unavailable") from None
        finally:
            self.lock.release()

    def admin_music(self, command, payload=None):
        if command not in ("admin-entities", "admin-spotify"):
            raise ManagerError("Unsupported admin command")
        if self.pending.exists() or not self.lock.acquire(blocking=False):
            raise ManagerError("Another manager operation is running")
        try:
            if command == "admin-spotify":
                if not isinstance(payload, dict) or payload.get("action") not in ("begin","exchange","confirm","cancel"):
                    raise ManagerError("Invalid Spotify action")
                if payload["action"] == "confirm" and (self.service() not in ("inactive","failed") or self.healthy()):
                    # The old process might otherwise overwrite the new refresh token.
                    return {"error_code":"stop_music"}
            completed = subprocess.run(
                [sys.executable, str(self.music / "paperpanel.py"), command],
                cwd=self.music, input="" if payload is None else json.dumps(payload),
                capture_output=True, text=True, timeout=30, check=False,
            )
            if completed.returncode:
                raise ManagerError("Music admin operation failed")
            result = json.loads(completed.stdout)
            if not isinstance(result,dict):
                raise ManagerError("Unexpected Music admin response")
            # Whitelist the response fields; never return token data/verifier.
            if command == "admin-entities" and set(result) == {"entities"}:
                return result
            if command == "admin-spotify":
                if set(result) == {"url","flow"}:
                    return result
                if set(result) in ({"account"},{"ok","account"}):
                    account = result["account"]
                    return {**({"ok":True} if result.get("ok") else {}),
                            "account":{"id":str(account["id"])[:200], "name":str(account["name"])[:200]}}
                if result == {"ok":True}:
                    return result
            raise ManagerError("Unexpected Music admin response")
        except (OSError, ValueError, KeyError, TypeError, subprocess.TimeoutExpired):
            raise ManagerError("Music admin unavailable") from None
        finally:
            self.lock.release()

    def alarms(self):
        # Only a read-only snapshot of Music's atomically replaced alarm file.
        # Edits must go through the running Music process and its scheduler lock.
        path = self.music / "alarms.json"
        try:
            fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as handle:
                info = os.fstat(handle.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_size > 512000:
                    raise ManagerError("Invalid alarm storage")
                data = handle.read(512001)
            if len(data) > 512000:
                raise ManagerError("Invalid alarm storage")
            store = json.loads(data)
            alarms, results = store["alarms"], store["results"]
            if not isinstance(alarms, list) or len(alarms) > 100 or not isinstance(results, dict):
                raise ManagerError("Invalid alarm storage")
            fields = ("id", "profile", "speaker", "name", "time", "days", "volume", "ramp", "duration", "snooze", "enabled")
            output = []
            for item in alarms:
                if not isinstance(item, dict):
                    raise ManagerError("Invalid alarm storage")
                record = {key: item[key] for key in fields}
                if not all(isinstance(record[k], str) and len(record[k]) <= 80 for k in ("id", "profile", "speaker", "name", "time")):
                    raise ManagerError("Invalid alarm storage")
                if not isinstance(record["days"], list) or any(type(day) is not int or day not in range(7) for day in record["days"]):
                    raise ManagerError("Invalid alarm storage")
                if any(type(record[k]) is not int or not 0 <= record[k] <= 180 for k in ("volume", "ramp", "duration", "snooze")) or type(record["enabled"]) is not bool:
                    raise ManagerError("Invalid alarm storage")
                record["repeat"] = item.get("repeat", True)
                record["date"] = item.get("date")
                if type(record["repeat"]) is not bool or not (record["date"] is None or isinstance(record["date"], str) and re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", record["date"])):
                    raise ManagerError("Invalid alarm storage")
                result = results.get(record["id"])
                record["result"] = result[:250] if isinstance(result, str) else None
                output.append(record)
            return {"alarms": output}
        except FileNotFoundError:
            return {"alarms": []}
        except (OSError, ValueError, TypeError, KeyError):
            raise ManagerError("Invalid alarm storage") from None

    def installed(self):
        try:
            return source_version((self.music / "paperpanel.py").read_bytes())
        except Exception:
            return None

    def service(self):
        result = systemctl("show", "--property=ActiveState", "--value")
        return result.stdout.strip() if result.returncode == 0 else "unknown"

    def healthy(self):
        try:
            config = json.loads((self.music / "config.json").read_text())
            host = config.get("host", "0.0.0.0")
            if host in ("0.0.0.0", "127.0.0.1", "localhost"):
                host = "127.0.0.1"
            elif host in ("::", "::1"):
                host = "[::1]"
            else:
                host = str(ipaddress.ip_address(host))
                if ":" in host:
                    host = "[" + host + "]"
            # Ready only when the actual local music HTTP endpoint responds.
            opener = build_opener(ProxyHandler({}))
            with opener.open("http://" + host + ":" + str(int(config["port"])) + "/api/profiles", timeout=2) as response:
                return isinstance(json.loads(response.read(65536)).get("profiles"), list)
        except Exception:
            return False

    def wait_healthy(self, timeout=50):
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if self.service() == "active" and self.healthy():
                return
            time.sleep(1)
        raise ManagerError("Music service did not become ready")

    def control(self, action):
        if action not in ("start", "stop", "restart"):
            raise ManagerError("Invalid service action")
        if systemctl(action).returncode:
            raise ManagerError("Service action failed")
        if action == "stop":
            if self.service() not in ("inactive", "failed"):
                raise ManagerError("Service did not stop")
        else:
            self.wait_healthy()

    def record(self, state, action, message):
        with self.meta_lock:
            self.job = {"id": self.job["id"], "state": state, "action": action, "message": message}
            self.events.appendleft({"time": int(time.time()), **self.job})

    def check(self):
        try:
            release = latest_release()
        except Exception:
            with self.meta_lock:
                self.checked = int(time.time())
                self.release_error = "Could not verify latest stable release"
            raise ManagerError("Release check failed") from None
        with self.meta_lock:
            self.checked = int(time.time())
            self.release, self.release_error = release, None

    def restore(self):
        # Recovery is only triggered for an unfinished update, including after a crash.
        self.control("stop")
        for filename in FILES:
            atomic_write(self.music / filename, (self.backup / filename).read_bytes())
        self.control("start")
        self.pending.unlink()

    def update(self, requested):
        current = self.installed()
        if not current or self.service() != "active" or not self.healthy():
            raise ManagerError("Start a healthy Music service before updating")
        self.check()
        release = self.release
        if not release or requested != release["version"] or version_tuple(requested) <= version_tuple(current):
            raise ManagerError("Requested version is not a newer stable release")
        contents = unpack_release(download(release["url"]), release)
        self.backup.mkdir(mode=0o700, exist_ok=True)
        for filename in FILES:
            original = self.music / filename
            if original.is_symlink() or not original.is_file():
                raise ManagerError("Unexpected local code file")
            atomic_write(self.backup / filename, original.read_bytes())
        atomic_write(self.pending, current.encode())
        try:
            self.record("running", "update", "Installing verified release")
            self.control("stop")
            for filename in FILES:
                atomic_write(self.music / filename, contents[filename])
            self.control("start")
            self.pending.unlink()
        except Exception:
            self.record("running", "update", "Restoring previous version")
            try:
                self.restore()
            except Exception:
                raise ManagerError("Recovery incomplete; local intervention required") from None
            raise ManagerError("Update failed; previous version restored") from None

    def execute(self, action, requested=None):
        try:
            if self.pending.exists():
                raise ManagerError("Interrupted update requires recovery")
            if action == "check":
                self.check()
            elif action == "update":
                self.update(requested)
            else:
                self.control(action)
            self.record("success", action, "Completed")
        except ManagerError as exc:
            self.record("error", action, str(exc))
        except Exception:
            self.record("error", action, "Operation failed; see local manager service")
        finally:
            self.lock.release()

    def submit(self, action, requested=None):
        if not self.lock.acquire(blocking=False):
            return None
        job_id = uuid.uuid4().hex
        with self.meta_lock:
            self.job["id"] = job_id
        self.record("running", action, "Working")
        threading.Thread(target=self.execute, args=(action, requested), daemon=True).start()
        return job_id

    def status(self):
        installed = self.installed()
        service = self.service()
        healthy = service == "active" and self.healthy()
        with self.meta_lock:
            release = self.release
            # A failed check is not evidence that the cached release is current.
            latest = None if self.release_error or self.checked is None else installed
            if latest and release and version_tuple(release["version"]) > version_tuple(latest):
                latest = release["version"]
            return {"api": 1, "id": self.ident, "manager_version": VERSION, "installed_version": installed,
                    "latest_version": latest, "release_notes": release["notes"] if release and latest == release["version"] else "",
                    "release_error": self.release_error, "last_checked": self.checked,
                    "service": service, "healthy": healthy, "job": dict(self.job), "events": list(self.events)}


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        pass

    def reply(self, body, code=200):
        data = json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def authorized(self):
        auth = self.headers.get("Authorization", "")
        if not hmac.compare_digest(auth.encode(), ("Bearer " + self.server.token).encode()):
            self.reply({"error": "Unauthorized"}, 401)
            return False
        return True

    def do_GET(self):
        if not self.authorized():
            return
        try:
            if self.path == "/v1/status":
                self.reply(self.server.manager.status())
            elif self.path == "/v1/schedules":
                self.reply(self.server.manager.schedules())
            elif self.path == "/v1/profiles":
                self.reply(self.server.manager.profiles())
            elif self.path == "/v1/entities":
                self.reply(self.server.manager.admin_music("admin-entities"))
            elif self.path == "/v1/alarms":
                self.reply(self.server.manager.alarms())
            else:
                self.reply({"error": "Not found"}, 404)
        except ManagerError as exc:
            self.reply({"error": str(exc)}, 400)
        except Exception:
            self.reply({"error": "Status unavailable"}, 503)

    def do_POST(self):
        if not self.authorized():
            return
        if self.path not in ("/v1/action", "/v1/schedules", "/v1/profiles", "/v1/spotify"):
            self.reply({"error": "Not found"}, 404)
            return
        try:
            size = int(self.headers.get("Content-Length", "0"))
            if not 0 < size <= (32000 if self.path in ("/v1/schedules", "/v1/profiles", "/v1/spotify") else 1024) or self.headers.get_content_type() != "application/json":
                raise ValueError()
            data = json.loads(self.rfile.read(size))
            if not isinstance(data, dict):
                raise ValueError()
            if self.path == "/v1/spotify":
                self.reply(self.server.manager.admin_music("admin-spotify", data))
                return
            if self.path in ("/v1/schedules", "/v1/profiles"):
                try:
                    self.reply(self.server.manager.schedules(data) if self.path == "/v1/schedules" else self.server.manager.profiles(data))
                except ManagerError as exc:
                    self.reply({"error": str(exc)}, 400)
                return
            action = data.get("action")
            if action not in ("start", "stop", "restart", "check", "update"):
                raise ValueError()
            if set(data) != ({"action", "version"} if action == "update" else {"action"}):
                raise ValueError()
            version = data.get("version")
            if action == "update":
                if not isinstance(version, str):
                    raise ValueError()
                version_tuple(version)
        except (ValueError, TypeError, ManagerError):
            self.reply({"error": "Invalid action"}, 400)
            return
        job_id = self.server.manager.submit(action, version)
        if not job_id:
            self.reply({"error": "Operation already running"}, 409)
            return
        self.reply({"accepted": True, "id": job_id}, 202)


class Server(ThreadingHTTPServer):
    daemon_threads = True

    def verify_request(self, request, address):
        return address[0] == self.allowed_ip

    def get_request(self):
        sock, address = self.socket.accept()
        sock.settimeout(8)
        # Reject outside addresses before the TLS handshake.
        if address[0] != self.allowed_ip:
            sock.close()
            raise OSError("Unapproved source")
        try:
            return self.context.wrap_socket(sock, server_side=True), address
        except (OSError, ssl.SSLError):
            sock.close()
            raise OSError("TLS handshake failed") from None


def initialize(base, allowed_ip):
    ipaddress.IPv4Address(allowed_ip)
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    base.chmod(0o700)
    cfg = base / "manager.json"
    if not cfg.exists():
        atomic_write(cfg, json.dumps({"id": str(uuid.uuid4()), "token": secrets.token_urlsafe(32),
                                     "allowed_ip": allowed_ip, "port": 8766}, indent=2).encode())
    data = json.loads(cfg.read_text())
    if data["allowed_ip"] != allowed_ip:
        raise ManagerError("Existing allowed_ip differs; edit manager.json locally and restart")
    cert, key = base / "cert.pem", base / "key.pem"
    if not cert.exists() and not key.exists():
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "3650",
                        "-subj", "/CN=PaperPanel Manager", "-keyout", str(key), "-out", str(cert)],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    if not cert.is_file() or not key.is_file():
        raise ManagerError("Missing certificate or key")
    key.chmod(0o600)
    fp = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
    print("Manager port:", data["port"])
    print("Manager token (keep private):", data["token"])
    print("TLS SHA-256 fingerprint:", fp)


def main():
    os.umask(0o077)
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--init", metavar="HA_IP")
    args = parser.parse_args()
    if args.init:
        initialize(BASE, args.init)
        return
    config = json.loads((BASE / "manager.json").read_text())
    manager = Manager(BASE, Path.home() / "paperpanel-music", config["id"])
    if manager.pending.exists():
        try:
            manager.restore()
            manager.record("success", "recovery", "Previous version restored")
        except Exception:
            manager.record("error", "recovery", "Recovery incomplete; local intervention required")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    context.load_cert_chain(BASE / "cert.pem", BASE / "key.pem")
    with Server(("0.0.0.0", int(config["port"])), Handler, bind_and_activate=False) as server:
        server.manager, server.token = manager, config["token"]
        server.allowed_ip, server.context = str(ipaddress.IPv4Address(config["allowed_ip"])), context
        server.server_bind()
        server.server_activate()
        def schedule_checks():
            while True:
                if not manager.pending.exists() and not manager.lock.locked():
                    # Do not replace the last user-visible operation on automatic checks.
                    if manager.lock.acquire(blocking=False):
                        try:
                            manager.check()
                        except ManagerError:
                            pass
                        finally:
                            manager.lock.release()
                time.sleep(3600)
        threading.Thread(target=schedule_checks, daemon=True).start()
        print("PaperPanel Manager listening on TLS port", config["port"], flush=True)
        server.serve_forever()


if __name__ == "__main__":
    main()
