"""Set up a manager using its locally printed fingerprint and secret."""
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType
from .api import ManagerClient, ManagerError
from .const import DOMAIN


class PaperPanelConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            try:
                client = ManagerClient(async_get_clientsession(self.hass), **user_input)
                info = await client.status()
            except ValueError:
                errors["base"] = "invalid_settings"
            except ManagerError:
                errors["base"] = "cannot_connect"
            else:
                await self.async_set_unique_id(info["id"])
                self._abort_if_unique_id_configured()
                return self.async_create_entry(title="PaperPanel " + user_input["host"], data=user_input)
        return self.async_show_form(
            step_id="user",
            data_schema=vol.Schema({
                vol.Required("host", default=(user_input or {}).get("host", "")): str,
                vol.Required("port", default=(user_input or {}).get("port", 8766)): vol.All(vol.Coerce(int), vol.Range(min=1, max=65535)),
                vol.Required("token"): TextSelector(TextSelectorConfig(type=TextSelectorType.PASSWORD)),
                vol.Required("fingerprint"): str,
            }),
            errors=errors,
        )
