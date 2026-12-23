from homeassistant.components.button import ButtonEntity, ButtonDeviceClass
from homeassistant.helpers.entity import EntityCategory
from .entity import PaperPanelEntity


async def async_setup_entry(hass, entry, async_add_entities):
    async_add_entities([Action(entry.runtime_data, action, name, icon) for action, name, icon in (
        ("start", "Start Music", "mdi:play"),
        ("stop", "Stop Music", "mdi:stop"),
        ("restart", "Restart Music", "mdi:restart"),
        ("check", "Check for updates", "mdi:update"),
    )])


class Action(PaperPanelEntity, ButtonEntity):
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, coordinator, action, name, icon):
        super().__init__(coordinator, action, name)
        self.action = action
        self._attr_icon = icon
        if action == "restart":
            self._attr_device_class = ButtonDeviceClass.RESTART

    async def async_press(self):
        await self.coordinator.run_action(self.action)
