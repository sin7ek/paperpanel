from homeassistant.components.binary_sensor import BinarySensorEntity, BinarySensorDeviceClass
from homeassistant.helpers.entity import EntityCategory
from .entity import PaperPanelEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([MusicHealth(entry.runtime_data, "healthy", "Music online")])


class MusicHealth(PaperPanelEntity, BinarySensorEntity):
    _attr_device_class = BinarySensorDeviceClass.CONNECTIVITY
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    @property
    def is_on(self):
        return self.coordinator.data["healthy"]
