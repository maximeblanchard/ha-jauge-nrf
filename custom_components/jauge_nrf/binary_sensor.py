"""Night/dark pause binary sensor for Jauge NRF."""
from __future__ import annotations

from homeassistant.components.binary_sensor import (
    BinarySensorDeviceClass,
    BinarySensorEntity,
)
from homeassistant.core import callback

from .const import DOMAIN
from .manager import JaugeNrfManager


async def async_setup_entry(hass, entry, async_add_entities):
    manager: JaugeNrfManager = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([JaugeNrfDarkModeSensor(entry.entry_id, manager)])


class JaugeNrfDarkModeSensor(BinarySensorEntity):
    _attr_has_entity_name = True
    _attr_name = "Mode nuit (en pause)"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM
    _attr_icon = "mdi:weather-night"

    def __init__(self, entry_id: str, manager: JaugeNrfManager) -> None:
        self._manager = manager
        self._attr_unique_id = f"{entry_id}_dark_mode"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry_id)},
            "name": manager.name,
            "manufacturer": "Melchioland",
            "model": "Jauge NRF",
            "configuration_url": f"homeassistant://navigate/jauges-nrf?entry={entry_id}",
        }
        self._unsub = None

    @property
    def is_on(self) -> bool:
        return self._manager.dark_paused

    async def async_added_to_hass(self):
        self._unsub = self._manager.add_listener(self._handle_update)

    async def async_will_remove_from_hass(self):
        if self._unsub:
            self._unsub()

    @callback
    def _handle_update(self):
        self.async_write_ha_state()
