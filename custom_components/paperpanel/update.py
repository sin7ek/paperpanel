from homeassistant.components.update import UpdateEntity, UpdateEntityFeature
from homeassistant.exceptions import HomeAssistantError
from .entity import PaperPanelEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([MusicUpdate(entry.runtime_data, "music_update", "Music")])


class MusicUpdate(PaperPanelEntity, UpdateEntity):
    _attr_supported_features = UpdateEntityFeature.INSTALL | UpdateEntityFeature.RELEASE_NOTES | UpdateEntityFeature.PROGRESS
    _attr_release_url = "https://github.com/sin7ek/paperpanel/releases"

    @property
    def installed_version(self):
        return self.coordinator.data.get("installed_version")

    @property
    def latest_version(self):
        return self.coordinator.data.get("latest_version")

    @property
    def in_progress(self):
        job = self.coordinator.data["job"]
        return job["action"] == "update" and job["state"] == "running"

    async def async_release_notes(self):
        return self.coordinator.data.get("release_notes", "")

    async def async_install(self, version, backup, **kwargs):
        if backup:
            raise HomeAssistantError("HA backups are not supported; Manager retains previous code")
        target = version or self.latest_version
        if not target or target != self.latest_version or target == self.installed_version:
            raise HomeAssistantError("No verified newer release available")
        await self.coordinator.run_action("update", target)
