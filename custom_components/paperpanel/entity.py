from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.update_coordinator import CoordinatorEntity
from .const import DOMAIN


class PaperPanelEntity(CoordinatorEntity):
    _attr_has_entity_name = True

    def __init__(self, coordinator, key, name):
        super().__init__(coordinator)
        ident = coordinator.data["id"]
        self._attr_unique_id = f"{ident}_{key}"
        self._attr_name = name
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, ident)}, name="PaperPanel", manufacturer="PaperPanel",
            model="Music Server", configuration_url="https://github.com/sin7ek/paperpanel",
        )
