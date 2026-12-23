"""HA transport tests without importing Home Assistant itself."""
import contextlib
import hashlib
import importlib.util
import io
import json
from pathlib import Path
import ssl
import tempfile
import threading
import unittest
from unittest.mock import patch

try:
    import aiohttp
except ImportError:
    aiohttp = None
from manager import paperpanel_manager as pm


@unittest.skipIf(aiohttp is None, "optional aiohttp transport tests require aiohttp")
class ClientTests(unittest.IsolatedAsyncioTestCase):
    async def test_pinned_tls_and_rejected_credentials(self):
        spec = importlib.util.spec_from_file_location("paperpanel_client_test", Path(__file__).parent / "custom_components/paperpanel/api.py")
        api = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(api)
        with tempfile.TemporaryDirectory() as path:
            base = Path(path)
            with contextlib.redirect_stdout(io.StringIO()):
                pm.initialize(base, "127.0.0.1")
            config = json.loads((base / "manager.json").read_text())
            context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            context.load_cert_chain(base / "cert.pem", base / "key.pem")
            fingerprint = hashlib.sha256(ssl.PEM_cert_to_DER_cert((base / "cert.pem").read_text())).hexdigest()
            manager = pm.Manager(base, base, config["id"])
            server = pm.Server(("127.0.0.1", 0), pm.Handler)
            server.manager, server.token, server.context, server.allowed_ip = manager, config["token"], context, "127.0.0.1"
            thread = threading.Thread(target=server.serve_forever, daemon=True)
            thread.start()
            try:
                async with aiohttp.ClientSession() as session:
                    correct = api.ManagerClient(session, "127.0.0.1", server.server_port, config["token"], fingerprint)
                    wrong_pin = api.ManagerClient(session, "127.0.0.1", server.server_port, config["token"], "ab" * 32)
                    wrong_token = api.ManagerClient(session, "127.0.0.1", server.server_port, "a" * 32, fingerprint)
                    with patch.object(manager, "service", return_value="inactive"):
                        self.assertEqual((await correct.status())["id"], config["id"])
                    with self.assertRaises(api.ManagerError):
                        await wrong_pin.status()
                    with self.assertRaises(api.ManagerError):
                        await wrong_token.status()
                    with patch.object(manager, "submit", return_value="accepted-job"):
                        self.assertEqual(await correct.action("restart"), "accepted-job")
            finally:
                server.shutdown()
                server.server_close()
                thread.join(timeout=3)
