"""Sensors for Jauge NRF (target angle + battery life projection)."""
from __future__ import annotations

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.core import callback

from .const import DOMAIN
from .manager import JaugeNrfManager


async def async_setup_entry(hass, entry, async_add_entities):
    manager: JaugeNrfManager = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        JaugeNrfTargetAngleSensor(entry.entry_id, manager),
        JaugeNrfBatteryLifeSensor(entry.entry_id, manager),
    ])


class JaugeNrfTargetAngleSensor(SensorEntity):
    _attr_has_entity_name = True
    _attr_name = "Angle cible"
    _attr_native_unit_of_measurement = "°"
    _attr_icon = "mdi:gauge"

    def __init__(self, entry_id: str, manager: JaugeNrfManager) -> None:
        self._manager = manager
        self._attr_unique_id = f"{entry_id}_target_angle"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry_id)},
            "name": manager.name,
            "manufacturer": "Melchioland",
            "model": "Jauge NRF",
            "configuration_url": f"homeassistant://navigate/jauges-nrf?entry={entry_id}",
        }
        self._unsub = None

    @property
    def native_value(self):
        return self._manager.target_angle

    @property
    def extra_state_attributes(self):
        return {
            "mode_nuit": self._manager.dark_paused,
            "last_sent_angle": self._manager.last_sent_angle,
            "source_value": self._manager.source_value,
            "ldr": self._manager.ldr_value,
            "ldr_threshold": self._manager.ldr_threshold,
            "min_delta": self._manager.min_delta,
            "servo_entity": self._manager.servo_entity,
            "ldr_entity": self._manager.ldr_entity,
            "battery_entity": self._manager.battery_entity,
        }

    async def async_added_to_hass(self):
        self._unsub = self._manager.add_listener(self._handle_update)

    async def async_will_remove_from_hass(self):
        if self._unsub:
            self._unsub()

    @callback
    def _handle_update(self):
        self.async_write_ha_state()


class JaugeNrfBatteryLifeSensor(SensorEntity):
    _attr_has_entity_name = True
    _attr_name = "Autonomie estimée"
    _attr_native_unit_of_measurement = "j"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:battery-clock"

    def __init__(self, entry_id: str, manager: JaugeNrfManager) -> None:
        self._manager = manager
        self._attr_unique_id = f"{entry_id}_battery_life"
        self._attr_device_info = {
            "identifiers": {(DOMAIN, entry_id)},
            "name": manager.name,
            "manufacturer": "Melchioland",
            "model": "Jauge NRF",
            "configuration_url": f"homeassistant://navigate/jauges-nrf?entry={entry_id}",
        }
        self._unsub = None

    @property
    def native_value(self):
        return self._manager.est_days

    @property
    def extra_state_attributes(self):
        return {
            "methode": self._manager.est_method,
            "mouvements_24h": self._manager.moves_24h,
            "conso_veille_mah_jour": round(self._manager.est_sleep_mah_day, 2),
            "conso_servo_mah_jour": round(self._manager.est_servo_mah_day, 2),
            "conso_totale_mah_jour": round(
                self._manager.est_sleep_mah_day + self._manager.est_servo_mah_day, 2
            ),
            "baisse_pct_jour": self._manager.hist_pct_per_day,
            "batterie_pct": self._manager.battery_pct,
            "batterie_mv": self._manager.battery_mv,
            "capacite_pile_mah": self._manager.battery_capacity_mah,
        }

    async def async_added_to_hass(self):
        self._unsub = self._manager.add_listener(self._handle_update)

    async def async_will_remove_from_hass(self):
        if self._unsub:
            self._unsub()

    @callback
    def _handle_update(self):
        self.async_write_ha_state()
