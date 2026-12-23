"""PaperPanel Manager integration."""
import asyncio
from datetime import timedelta
import logging
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.update_coordinator import DataUpdateCoordinator, UpdateFailed
from .api import ManagerClient, ManagerError
from .const import DOMAIN, PLATFORMS

_LOGGER = logging.getLogger(__name__)


class PaperPanelCoordinator(DataUpdateCoordinator):
    def __init__(self, hass, entry):
        super().__init__(hass, _LOGGER, name=DOMAIN, update_interval=timedelta(seconds=5))
        self.client = ManagerClient(async_get_clientsession(hass), **entry.data)
        self.action_lock = asyncio.Lock()

    async def _async_update_data(self):
        try:
            return await self.client.status()
        except ManagerError as exc:
            raise UpdateFailed(str(exc)) from exc

    async def run_action(self, action, version=None):
        if self.action_lock.locked():
            raise HomeAssistantError("Another PaperPanel operation is running")
        async with self.action_lock:
            try:
                job_id = await self.client.action(action, version)
                # The agent continues independently if HA disconnects mid-operation.
                async with asyncio.timeout(240):
                    while True:
                        info = await self.client.status()
                        self.async_set_updated_data(info)
                        job = info["job"]
                        if job.get("id") != job_id:
                            raise ManagerError("Operation result replaced")
                        if job["state"] == "success":
                            return
                        if job["state"] == "error":
                            raise ManagerError(job["message"])
                        await asyncio.sleep(2)
            except (ManagerError, TimeoutError) as exc:
                raise HomeAssistantError(str(exc) or "Operation timed out; check manager status") from exc


async def async_setup_entry(hass, entry):
    coordinator = PaperPanelCoordinator(hass, entry)
    await coordinator.async_config_entry_first_refresh()
    entry.runtime_data = coordinator
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(hass, entry):
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
