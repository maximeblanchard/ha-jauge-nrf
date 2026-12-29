"""Config flow for Jauge NRF (device-based auto-discovery)."""
from __future__ import annotations

import voluptuous as vol
from homeassistant import config_entries
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, selector

from .const import (
    CONF_BATTERY_CAPACITY_MAH,
    CONF_DEVICE_ID,
    CONF_LDR_THRESHOLD,
    CONF_MIN_DELTA,
    CONF_NAME,
    CONF_SERVO_CURRENT_MA,
    CONF_SLEEP_CURRENT_UA,
    CONF_SOURCE_ENTITY,
    CONF_TABLE,
    DEFAULT_BATTERY_CAPACITY_MAH,
    DEFAULT_LDR_THRESHOLD,
    DEFAULT_MIN_DELTA,
    DEFAULT_NAME,
    DEFAULT_SERVO_CURRENT_MA,
    DEFAULT_SLEEP_CURRENT_UA,
    DEFAULT_TABLE,
    DOMAIN,
)
from .manager import parse_table, resolve_device_entities


def _get_jauge_device_options(hass: HomeAssistant) -> list[selector.SelectOptionDict]:
    """Return only Jauge NRF devices (model_id == Jauge_NRF_v1 or having a servo entity)."""
    dev_reg = dr.async_get(hass)
    options: list[selector.SelectOptionDict] = []
    for dev in dev_reg.devices.values():
        if dev.manufacturer != "Melchioland":
            continue
        is_jauge = (
            getattr(dev, "model_id", None) == "Jauge_NRF_v1"
            or (dev.model and "Jauge_NRF" in dev.model)
            or "servo" in resolve_device_entities(hass, dev.id)
        )
        if not is_jauge:
            continue
        label = dev.name_by_user or dev.name or dev.id
        options.append(selector.SelectOptionDict(value=dev.id, label=label))
    options.sort(key=lambda o: o["label"].lower())
    return options


def _build_schema(hass: HomeAssistant, defaults: dict) -> vol.Schema:
    device_options = _get_jauge_device_options(hass)
    if device_options:
        device_field = selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=device_options,
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        )
    else:
        # Fallback if no matching device exists yet
        device_field = selector.DeviceSelector(
            selector.DeviceSelectorConfig(manufacturer="Melchioland")
        )

    return vol.Schema(
        {
            vol.Required(CONF_NAME, default=defaults.get(CONF_NAME, DEFAULT_NAME)): str,
            vol.Required(
                CONF_SOURCE_ENTITY, default=defaults.get(CONF_SOURCE_ENTITY, "")
            ): selector.EntitySelector(
                selector.EntitySelectorConfig(domain=["sensor", "input_number"])
            ),
            vol.Required(
                CONF_DEVICE_ID, default=defaults.get(CONF_DEVICE_ID, "")
            ): device_field,
            vol.Required(
                CONF_LDR_THRESHOLD,
                default=defaults.get(CONF_LDR_THRESHOLD, DEFAULT_LDR_THRESHOLD),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=100, step=1, mode="box", unit_of_measurement="%")
            ),
            vol.Required(
                CONF_MIN_DELTA,
                default=defaults.get(CONF_MIN_DELTA, DEFAULT_MIN_DELTA),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=1, max=30, step=1, mode="box", unit_of_measurement="°")
            ),
            vol.Required(
                CONF_TABLE, default=defaults.get(CONF_TABLE, DEFAULT_TABLE)
            ): str,
            vol.Required(
                CONF_BATTERY_CAPACITY_MAH,
                default=defaults.get(CONF_BATTERY_CAPACITY_MAH, DEFAULT_BATTERY_CAPACITY_MAH),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=100, max=5000, step=50, mode="box", unit_of_measurement="mAh")
            ),
            vol.Required(
                CONF_SLEEP_CURRENT_UA,
                default=defaults.get(CONF_SLEEP_CURRENT_UA, DEFAULT_SLEEP_CURRENT_UA),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=1, max=1000, step=1, mode="box", unit_of_measurement="µA")
            ),
            vol.Required(
                CONF_SERVO_CURRENT_MA,
                default=defaults.get(CONF_SERVO_CURRENT_MA, DEFAULT_SERVO_CURRENT_MA),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=20, max=1000, step=10, mode="box", unit_of_measurement="mA")
            ),
        }
    )


class JaugeNrfConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            if len(parse_table(user_input.get(CONF_TABLE, ""))) < 2:
                errors[CONF_TABLE] = "invalid_table"
            elif "servo" not in resolve_device_entities(self.hass, user_input.get(CONF_DEVICE_ID, "")):
                errors[CONF_DEVICE_ID] = "no_servo_entity"
            else:
                return self.async_create_entry(
                    title=user_input[CONF_NAME], data=user_input
                )
        return self.async_show_form(
            step_id="user", data_schema=_build_schema(self.hass, user_input or {}), errors=errors
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return JaugeNrfOptionsFlow(config_entry)


class JaugeNrfOptionsFlow(config_entries.OptionsFlow):
    def __init__(self, config_entry) -> None:
        self._entry = config_entry

    async def async_step_init(self, user_input=None):
        errors = {}
        if user_input is not None:
            if len(parse_table(user_input.get(CONF_TABLE, ""))) < 2:
                errors[CONF_TABLE] = "invalid_table"
            elif "servo" not in resolve_device_entities(self.hass, user_input.get(CONF_DEVICE_ID, "")):
                errors[CONF_DEVICE_ID] = "no_servo_entity"
            else:
                return self.async_create_entry(title="", data=user_input)

        current = {**self._entry.data, **self._entry.options}
        return self.async_show_form(
            step_id="init", data_schema=_build_schema(self.hass, current), errors=errors
        )
