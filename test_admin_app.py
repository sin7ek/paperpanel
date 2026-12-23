"""HA ingress app tests. No real HA credentials, speakers, or network endpoints."""
import contextlib
import hashlib
import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import io
import json
from pathlib import Path
import ssl
import tempfile
import threading
import unittest

from manager import paperpanel_manager as pm
from paperpanel_admin import server as admin

HOST = "127.0.0.1"
PASSWORD = "example-test-password"
TOKEN = "test_" + "a"*38
HEADER = {"X-PaperPanel-Admin":"1"}


def config(**kwargs):
    return admin.Settings(dict(manager_host=HOST,manager_port=8766,manager_token=TOKEN,
                               manager_fingerprint="aa"*32,admin_password=PASSWORD,music_port=8765,**kwargs))


class DummyManager:
    def __init__(self):
        self.calls = []
    def request(self, method, path, body=None):
        self.calls.append((method,path,body))
        return {"ok":True}


class AdminTests(unittest.TestCase):
    def setUp(self):
        self.client = DummyManager()
        self.server = admin.Server((HOST,0), settings=config(), ingress_ip=HOST, client=self.client)
        self.thread = threading.Thread(target=self.server.serve_forever,daemon=True)
        self.thread.start()
        self.addCleanup(self.close)

    def close(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=3)

    def call(self, method,path,body=None,headers=None):
        conn = http.client.HTTPConnection(HOST,self.server.server_port,timeout=4)
        h = dict(headers or {})
        if body is not None:
            h["Content-Type"]="application/json"
            body=json.dumps(body)
        try:
            conn.request(method,path,body,headers=h)
            response = conn.getresponse()
            data=response.read()
            return response.status,response.headers,data
        finally:
            conn.close()

    def login(self):
        status,_,data=self.call("POST","/api/login",{"password":PASSWORD},HEADER)
        self.assertEqual(status,200)
        return {**HEADER,"X-PaperPanel-Session":json.loads(data)["session"]}

    def test_ingress_and_assets(self):
        status,headers,data=self.call("GET","/")
        self.assertEqual(status,200)
        self.assertIn(b"PaperPanel",data)
        self.assertIn("frame-ancestors 'self'",headers["Content-Security-Policy"])
        self.server.ingress_ip="172.30.32.2"
        self.assertEqual(self.call("GET","/")[0],403)
        self.assertEqual(self.call("GET","/api/status",headers=HEADER)[0],403)
        self.assertFalse(self.client.calls)

    def test_login_and_csrf_header(self):
        self.assertEqual(self.call("GET","/api/status",headers=HEADER)[0],401)
        self.assertEqual(self.call("POST","/api/login",{"password":PASSWORD})[0],403)
        headers=self.login()
        self.assertEqual(self.call("GET","/api/status",headers=headers)[0],200)
        self.assertEqual(self.call("POST","/api/action",{"action":"check"},headers)[0],200)
        self.assertEqual(self.client.calls,[("GET","/v1/status",None),("POST","/v1/action",{"action":"check"})])
        self.assertEqual(self.call("POST","/api/logout",{},headers)[0],200)
        self.assertEqual(self.call("GET","/api/status",headers=headers)[0],401)

    def test_no_generic_proxy_or_unrestricted_actions(self):
        headers=self.login()
        self.assertEqual(self.call("POST","/api/action",{"action":"shell","cmd":"id"},headers)[0],400)
        self.assertEqual(self.call("POST","/api/action",{"action":"restart","extra":"value"},headers)[0],400)
        self.assertEqual(self.call("POST","/api/action",{"action":"update","version":"main"},headers)[0],400)
        self.assertEqual(self.call("GET","/api/../../manager.json",headers=headers)[0],404)
        self.assertEqual(self.call("POST","/api/alarms",{"action":"delete"},headers)[0],404)
        self.assertFalse(self.client.calls)

    def test_spotify_and_discovery_require_admin_session(self):
        self.assertEqual(self.call("GET","/api/entities",headers=HEADER)[0],401)
        self.assertEqual(self.call("POST","/api/spotify",{"action":"begin"},HEADER)[0],401)
        headers=self.login()
        self.assertEqual(self.call("GET","/api/entities",headers=headers)[0],200)
        self.assertEqual(self.call("POST","/api/spotify",{"action":"begin"},headers)[0],200)

    def test_secret_values_not_returned(self):
        headers=self.login()
        status,_,data=self.call("GET","/api/info",headers=headers)
        self.assertEqual(status,200)
        self.assertNotIn(TOKEN.encode(),data)
        self.assertNotIn(PASSWORD.encode(),data)
        self.assertEqual(json.loads(data)["music_url"],"http://127.0.0.1:8765/")

    def test_rate_limit_and_expiry(self):
        now=[0]
        session=admin.Sessions(clock=lambda:now[0])
        for _ in range(5):
            with self.assertRaises(admin.ApiError):
                session.login("wrong",PASSWORD)
        with self.assertRaises(admin.ApiError) as err:
            session.login(PASSWORD,PASSWORD)
        self.assertEqual(err.exception.code,429)
        now[0]+=61
        token=session.login(PASSWORD,PASSWORD)
        session.require(token)
        now[0]+=admin.SESSION_IDLE
        with self.assertRaises(admin.ApiError):
            session.require(token)


class PinTests(unittest.TestCase):
    def test_pin_checked_before_token_and_redirect_not_followed(self):
        received=[]
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args):pass
            def do_GET(self):
                received.append((self.path,self.headers.get("Authorization")))
                if self.path=="/v1/profiles":
                    self.send_response(302)
                    self.send_header("Location","https://127.0.0.1/v1/status")
                    self.end_headers();return
                self.send_response(200)
                self.send_header("Content-Type","application/json")
                self.end_headers()
                self.wfile.write(b'{"ok":true}')
        with tempfile.TemporaryDirectory() as tmp:
            base=Path(tmp)
            with contextlib.redirect_stdout(io.StringIO()):
                pm.initialize(base,HOST)
            ctx=ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(base/"cert.pem",base/"key.pem")
            fingerprint=hashlib.sha256(ssl.PEM_cert_to_DER_cert((base/"cert.pem").read_text())).hexdigest()
            server=ThreadingHTTPServer((HOST,0),Handler)
            server.socket=ctx.wrap_socket(server.socket,server_side=True)
            thread=threading.Thread(target=server.serve_forever,daemon=True);thread.start()
            try:
                raw={"manager_host":HOST,"manager_port":server.server_port,"manager_token":TOKEN,
                     "manager_fingerprint":"ab"*32,"admin_password":PASSWORD}
                bad=admin.ManagerClient(admin.Settings(raw))
                with self.assertRaises(admin.ApiError):
                    bad.request("GET","/v1/status")
                self.assertEqual(received,[])
                raw["manager_fingerprint"]=fingerprint
                good=admin.ManagerClient(admin.Settings(raw))
                self.assertEqual(good.request("GET","/v1/status"),{"ok":True})
                self.assertEqual(received,[("/v1/status","Bearer "+TOKEN)])
                with self.assertRaises(admin.ApiError):
                    good.request("GET","/v1/profiles")
                self.assertEqual(len(received),2)
                with self.assertRaises(admin.ApiError):
                    good.request("GET","/anything-else")
            finally:
                server.shutdown();server.server_close();thread.join(timeout=3)
