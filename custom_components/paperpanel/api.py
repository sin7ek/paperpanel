"""Authenticated client; pinned certificate, no redirects or cleartext."""
import asyncio
import ipaddress
import re
import aiohttp


class ManagerError(Exception):
    """Safe, credential-free client exception."""


class ManagerClient:
    def __init__(self, session, host, port, token, fingerprint):
        ip = str(ipaddress.IPv4Address(host))
        if not 1 <= int(port) <= 65535:
            raise ValueError("Invalid port")
        fingerprint = fingerprint.replace(":", "").strip()
        if not re.fullmatch(r"[a-fA-F0-9]{64}", fingerprint):
            raise ValueError("Invalid certificate fingerprint")
        if not re.fullmatch(r"[A-Za-z0-9_-]{32,128}", token.strip()):
            raise ValueError("Invalid manager token")
        self.session = session
        self.url = f"https://{ip}:{int(port)}"
        self.pin = aiohttp.Fingerprint(bytes.fromhex(fingerprint))
        self.headers = {"Authorization": "Bearer " + token.strip()}

    async def request(self, method, path, **kwargs):
        try:
            async with self.session.request(
                method, self.url + path, headers=self.headers, ssl=self.pin,
                allow_redirects=False, timeout=aiohttp.ClientTimeout(total=15), **kwargs
            ) as response:
                if response.status == 401:
                    raise ManagerError("Manager token rejected")
                if response.status == 409:
                    raise ManagerError("Another operation is running")
                if response.status not in (200, 202):
                    raise ManagerError(f"Manager returned HTTP {response.status}")
                return await response.json()
        except (aiohttp.ClientError, asyncio.TimeoutError, ValueError) as exc:
            raise ManagerError("Manager unreachable or certificate mismatch") from exc

    async def status(self):
        data = await self.request("GET", "/v1/status")
        if not isinstance(data, dict) or data.get("api") != 1 or not isinstance(data.get("id"), str) or not isinstance(data.get("job"), dict):
            raise ManagerError("Incompatible manager API")
        return data

    async def action(self, action, version=None):
        data = {"action": action}
        if version is not None:
            data["version"] = version
        result = await self.request("POST", "/v1/action", json=data)
        if not isinstance(result, dict) or not result.get("accepted") or not result.get("id"):
            raise ManagerError("Manager did not accept action")
        return result["id"]

    async def schedules(self, settings=None):
        if settings is None:
            data = await self.request("GET", "/v1/schedules")
        else:
            data = await self.request("POST", "/v1/schedules", json=settings)
        if not isinstance(data, dict) or set(data) != {"settings", "profiles", "speakers"}:
            raise ManagerError("Incompatible scheduler response")
        return data

    async def profiles(self, settings=None):
        if settings is None:
            data = await self.request("GET", "/v1/profiles")
        else:
            data = await self.request("POST", "/v1/profiles", json=settings)
        if not isinstance(data, dict) or set(data) != {"profiles"}:
            raise ManagerError("Incompatible profile response")
        return data
