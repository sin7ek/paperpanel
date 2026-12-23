import hashlib
import http.client
import io
import json
from pathlib import Path
import ssl
import tempfile
import threading
import unittest
from unittest.mock import patch
import zipfile

from manager import paperpanel_manager as pm


def package(version="0.3.2", extra=None):
    files = {name: b"# Python module\n" for name in pm.FILES}
    files["paperpanel.py"] = ('VERSION = "' + version + '"\n').encode()
    files["index.html"] = b"<html>Updated</html>"
    if extra:
        files.update(extra)
    stream = io.BytesIO()
    with zipfile.ZipFile(stream, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in files.items():
            z.writestr(name, data)
    data = stream.getvalue()
    return data, {"size": len(data), "version": version, "digest": hashlib.sha256(data).hexdigest(),
                  "url": "https://github.com/" + pm.REPO + "/releases/download/v" + version + "/" + pm.ASSET, "notes": "Test"}


class ManagerTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        base = Path(self.temp.name)
        self.music = base / "music"
        self.music.mkdir()
        self.state = base / "manager"
        self.state.mkdir()
        self.manager = pm.Manager(self.state, self.music, "test")
        for name in pm.FILES:
            (self.music / name).write_bytes(b"VERSION = '0.3.1'\n" if name == "paperpanel.py" else b"old")
        self.protected = {"config.json": b'{"port": 8765}', ".ha-token": b"private", "spotify-token.json": b"private2"}
        for name, value in self.protected.items():
            (self.music / name).write_bytes(value)

    def verify_untouched(self):
        for name, value in self.protected.items():
            self.assertEqual((self.music / name).read_bytes(), value)

    def test_alarm_overview_is_read_only_and_sanitized(self):
        path = self.music / "alarms.json"
        self.assertEqual(self.manager.alarms(), {"alarms":[]})
        record = {"id":"a"*32,"profile":"default","speaker":"default","name":"Wekker",
                  "time":"10:00","days":[0,1],"volume":60,"ramp":10,"duration":30,
                  "snooze":10,"enabled":True,"target":"private playlist","created":123}
        data = {"alarms":[record],"results":{record["id"]:"Klaar"},"claims":{},"defaults":{}}
        path.write_text(json.dumps(data))
        before = path.read_bytes()
        result = self.manager.alarms()["alarms"][0]
        self.assertTrue(result["repeat"])
        self.assertEqual(result["volume"],60)
        self.assertEqual(result["result"],"Klaar")
        self.assertNotIn("target",result)
        self.assertEqual(path.read_bytes(),before)
        record.update(repeat=False,date="2026-12-24",days=[])
        path.write_text(json.dumps(data))
        self.assertFalse(self.manager.alarms()["alarms"][0]["repeat"])
        self.assertEqual(self.manager.alarms()["alarms"][0]["date"],"2026-12-24")
        path.unlink()
        path.symlink_to(self.music / ".ha-token")
        with self.assertRaises(pm.ManagerError):
            self.manager.alarms()
        self.verify_untouched()

    def test_release_validation(self):
        data, release = package()
        self.assertEqual(pm.source_version(pm.unpack_release(data, release)["paperpanel.py"]), "0.3.2")
        with self.assertRaises(pm.ManagerError):
            pm.unpack_release(data, dict(release, digest="0"*64))
        with self.assertRaises(pm.ManagerError):
            pm.unpack_release(*package(extra={"../config.json": b"bad"}))
        with self.assertRaises(pm.ManagerError):
            pm.unpack_release(data, dict(release, version="0.3.3"))
        with self.assertRaises(SyntaxError):
            pm.unpack_release(*package(extra={"spotify_api.py": b"def invalid("}))

    def test_stable_release_metadata(self):
        data, release = package()
        response = {"tag_name": "v0.3.2", "draft": False, "prerelease": False, "body": "Notes",
                    "assets": [{"name": pm.ASSET, "browser_download_url": release["url"],
                                "size": len(data), "digest": "sha256:" + release["digest"]}]}
        with patch.object(pm, "download", return_value=json.dumps(response).encode()):
            self.assertEqual(pm.latest_release()["version"], "0.3.2")
        response["assets"][0]["digest"] = None
        with patch.object(pm, "download", return_value=json.dumps(response).encode()):
            with self.assertRaises(pm.ManagerError):
                pm.latest_release()

    def test_update_success(self):
        data, release = package()
        with patch.object(pm, "latest_release", return_value=release), patch.object(pm, "download", return_value=data), \
             patch.object(self.manager, "service", return_value="active"), patch.object(self.manager, "healthy", return_value=True), \
             patch.object(self.manager, "control") as control:
            self.manager.update("0.3.2")
            self.assertEqual([x.args[0] for x in control.call_args_list], ["stop", "start"])
        self.assertEqual(self.manager.installed(), "0.3.2")
        self.assertEqual(pm.source_version((self.manager.backup / "paperpanel.py").read_bytes()), "0.3.1")
        self.assertFalse(self.manager.pending.exists())
        self.verify_untouched()

    def test_update_failure_rolls_back(self):
        data, release = package()
        with patch.object(pm, "latest_release", return_value=release), patch.object(pm, "download", return_value=data), \
             patch.object(self.manager, "service", return_value="active"), patch.object(self.manager, "healthy", return_value=True), \
             patch.object(self.manager, "control", side_effect=[None, pm.ManagerError("Failed"), None, None]):
            with self.assertRaisesRegex(pm.ManagerError, "previous version restored"):
                self.manager.update("0.3.2")
        self.assertEqual(self.manager.installed(), "0.3.1")
        self.assertFalse(self.manager.pending.exists())
        self.verify_untouched()

    def test_downgrade_and_unhealthy_rejected(self):
        data, release = package("0.3.0")
        with patch.object(pm, "latest_release", return_value=release), patch.object(self.manager, "service", return_value="active"), \
             patch.object(self.manager, "healthy", return_value=True), patch.object(pm, "download") as fetch:
            with self.assertRaises(pm.ManagerError):
                self.manager.update("0.3.0")
            fetch.assert_not_called()
        with patch.object(self.manager, "service", return_value="inactive"):
            with self.assertRaises(pm.ManagerError):
                self.manager.update("0.3.2")
        self.verify_untouched()

    def test_recovery(self):
        self.manager.backup.mkdir()
        for name in pm.FILES:
            (self.manager.backup / name).write_bytes((self.music / name).read_bytes())
        self.manager.pending.write_text("0.3.1")
        (self.music / "paperpanel.py").write_text("VERSION = '0.3.2'")
        with patch.object(self.manager, "control"):
            self.manager.restore()
        self.assertEqual(self.manager.installed(), "0.3.1")
        self.verify_untouched()

    def test_concurrent_action_rejected(self):
        self.manager.lock.acquire()
        try:
            self.assertIsNone(self.manager.submit("stop"))
        finally:
            self.manager.lock.release()

    def test_tls_api_and_allowlisted_actions(self):
        import contextlib
        with contextlib.redirect_stdout(io.StringIO()):
            pm.initialize(self.state, "127.0.0.1")
        config = json.loads((self.state / "manager.json").read_text())
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(self.state / "cert.pem", self.state / "key.pem")
        server = pm.Server(("127.0.0.1", 0), pm.Handler)
        server.manager, server.token, server.context, server.allowed_ip = self.manager, config["token"], context, "127.0.0.1"
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        client_context = ssl.create_default_context(cafile=str(self.state / "cert.pem"))
        # The certificate has a local CN, not an IP SAN; HA uses an exact SHA256 pin.
        client_context.check_hostname = False
        def call(method, path, body=None, token=None):
            c = http.client.HTTPSConnection("127.0.0.1", server.server_port, context=client_context, timeout=5)
            headers = {"Content-Type": "application/json"}
            if token:
                headers["Authorization"] = "Bearer " + token
            try:
                c.request(method, path, body=json.dumps(body) if body is not None else None, headers=headers)
                r = c.getresponse()
                return r.status, json.loads(r.read())
            finally:
                c.close()
        token = config["token"]
        self.assertEqual(call("GET", "/v1/status")[0], 401)
        self.assertEqual(call("GET", "/v1/status", token="bad")[0], 401)
        with patch.object(self.manager, "service", return_value="inactive"):
            status, body = call("GET", "/v1/status", token=token)
            self.assertEqual(status, 200)
            self.assertEqual(body["installed_version"], "0.3.1")
            self.assertNotIn(token, json.dumps(body))
        with patch.object(self.manager, "submit", return_value="job") as submit:
            self.assertEqual(call("POST", "/v1/action", {"action": "reboot"}, token)[0], 400)
            self.assertEqual(call("POST", "/v1/action", {"action": "stop", "unit": "other.service"}, token)[0], 400)
            self.assertEqual(call("POST", "/v1/action", {"action": "update", "version": "../../../bad"}, token)[0], 400)
            submit.assert_not_called()
            self.assertEqual(call("POST", "/v1/action", {"action": "restart"}, token)[0], 202)
            submit.assert_called_once_with("restart", None)


if __name__ == "__main__":
    unittest.main()
