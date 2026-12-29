"""Force sync button for Jauge NRF."""
from __future__ import annotations

from homeassistant.components.button import ButtonEntity

from .const import DOMAIN
from .manager import JaugeNrfManager, build_device_info


async def async_setup_entry(hass, entry, async_add_entities):
    manager: JaugeNrfManager = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([JaugeNrfSyncButton(hass, entry.entry_id, manager)])


class JaugeNrfSyncButton(ButtonEntity):
    _attr_has_entity_name = True
    _attr_name = "Forcer synchro"
    _attr_icon = "mdi:sync"

    def __init__(self, hass, entry_id: str, manager: JaugeNrfManager) -> None:
        self._manager = manager
        self._attr_unique_id = f"{entry_id}_force_sync"
        self._attr_device_info = build_device_info(hass, entry_id, manager.name)

    async def async_press(self):
        await self._manager.async_force_sync()
