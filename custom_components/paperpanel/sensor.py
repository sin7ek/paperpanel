from homeassistant.components.sensor import SensorEntity
from homeassistant.helpers.entity import EntityCategory
from .entity import PaperPanelEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([Status(entry.runtime_data, key, name) for key, name in (
        ("service", "Music service"),
        ("manager_version", "Manager version"),
        ("installed_version", "Music version"),
        ("job", "Last operation"),
        ("release_error", "Release check"),
    )])


class Status(PaperPanelEntity, SensorEntity):
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, key, name):
        super().__init__(coordinator, key, name)
        self.key = key

    @property
    def native_value(self):
        data = self.coordinator.data
        if self.key == "job":
            return data["job"]["state"]
        if self.key == "release_error":
            return "Error" if data.get("release_error") else ("OK" if data.get("last_checked") else "Not checked")
        return data.get(self.key)

    @property
    def extra_state_attributes(self):
        if self.key == "job":
            return {"action": self.coordinator.data["job"]["action"],
                    "message": self.coordinator.data["job"]["message"],
                    "recent_operations": self.coordinator.data["events"]}
        if self.key == "release_error":
            return {"message": self.coordinator.data.get("release_error"),
                    "last_checked_unix": self.coordinator.data.get("last_checked")}
        return None
