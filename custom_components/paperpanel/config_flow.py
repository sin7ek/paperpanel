"""Set up a manager using its locally printed fingerprint and secret."""
import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import callback
from homeassistant.helpers.aiohttp_client import async_get_clientsession
from homeassistant.helpers.selector import TextSelector, TextSelectorConfig, TextSelectorType
from .api import ManagerClient, ManagerError
from .const import DOMAIN


class PaperPanelConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return ScheduleOptions()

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

class ScheduleOptions(config_entries.OptionsFlow):
    """Quiet hours live in Music settings; do not duplicate them in HA."""

    async def async_step_init(self, user_input=None):
        self.client = ManagerClient(async_get_clientsession(self.hass), **self.config_entry.data)
        try:
            self.info = await self.client.schedules()
        except ManagerError:
            return self.async_abort(reason="scheduler_unavailable")
        return self.async_show_menu(step_id="init", menu_options=["profile", "speaker", "timezone"])

    async def async_step_profile(self, user_input=None):
        choices = {p["id"]: p["name"] for p in self.info["profiles"]}
        if user_input is not None:
            self.selected = user_input["profile"]
            return await self.async_step_profile_settings()
        return self.async_show_form(step_id="profile", data_schema=vol.Schema({
            vol.Required("profile"): vol.In(choices),
        }))

    async def async_step_profile_settings(self, user_input=None):
        errors = {}
        settings = self.info["settings"]
        rule = settings["profiles"][self.selected]
        if user_input is not None:
            slots = [slot.strip() for slot in user_input["quiet"].split(",") if slot.strip()]
            next_settings = {**settings, "profiles": {**settings["profiles"], self.selected: {
                "role": user_input["role"], "quiet": slots, "override": user_input["override"],
            }}}
            profile = next(p for p in self.info["profiles"] if p["id"] == self.selected)
            if user_input["override"] and (user_input["role"] != "parent" or not profile["pin"]):
                errors["base"] = "pin_required"
            else:
                try:
                    await self.client.schedules(next_settings)
                except ManagerError:
                    errors["base"] = "invalid_schedule"
                else:
                    return self.async_create_entry(title="", data={})
        return self.async_show_form(step_id="profile_settings", errors=errors, data_schema=vol.Schema({
            vol.Required("role", default=rule["role"]): vol.In({"child": "Child", "parent": "Parent"}),
            vol.Optional("quiet", default=", ".join(rule["quiet"])): str,
            vol.Required("override", default=rule["override"]): bool,
        }))

    async def async_step_speaker(self, user_input=None):
        choices = {p[0]: p[1] + " (" + p[0] + ")" for p in self.info["speakers"]}
        if user_input is not None:
            self.selected = user_input["speaker"]
            return await self.async_step_speaker_settings()
        return self.async_show_form(step_id="speaker", data_schema=vol.Schema({
            vol.Required("speaker"): vol.In(choices),
        }))

    async def async_step_speaker_settings(self, user_input=None):
        errors = {}
        settings = self.info["settings"]
        protection = settings["protected_speakers"]
        slots = protection.get(self.selected, [])
        if user_input is not None:
            new = dict(protection)
            if user_input["enabled"]:
                new[self.selected] = [v.strip() for v in user_input["quiet"].split(",") if v.strip()]
            else:
                new.pop(self.selected, None)
            try:
                await self.client.schedules({**settings, "protected_speakers": new})
            except ManagerError:
                errors["base"] = "invalid_schedule"
            else:
                return self.async_create_entry(title="", data={})
        return self.async_show_form(step_id="speaker_settings", errors=errors, data_schema=vol.Schema({
            vol.Required("enabled", default=bool(slots)): bool,
            vol.Required("quiet", default=", ".join(slots or ["20:30-07:00"])): str,
        }))

    async def async_step_timezone(self, user_input=None):
        errors = {}
        settings = self.info["settings"]
        if user_input is not None:
            try:
                await self.client.schedules({**settings, "timezone": user_input["timezone"]})
            except ManagerError:
                errors["base"] = "invalid_schedule"
            else:
                return self.async_create_entry(title="", data={})
        return self.async_show_form(step_id="timezone", errors=errors, data_schema=vol.Schema({
            vol.Required("timezone", default=settings["timezone"]): str,
        }))
