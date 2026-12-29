"""Config flow for Jauge NRF with interactive live-test mapping editor."""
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
    CONF_SOURCE_ENTITY,
    CONF_TABLE,
    DEFAULT_BATTERY_CAPACITY_MAH,
    DEFAULT_LDR_THRESHOLD,
    DEFAULT_MIN_DELTA,
    DEFAULT_NAME,
    DEFAULT_TABLE,
    DOMAIN,
)
from .manager import parse_table, resolve_device_entities


def _format_table(pts: list[tuple[float, float]]) -> str:
    return ", ".join(
        f"{int(x) if x.is_integer() else x}:{int(y) if y.is_integer() else y}"
        for x, y in sorted(pts, key=lambda p: p[0])
    )


def _format_table_md(pts: list[tuple[float, float]]) -> str:
    if not pts:
        return "_(aucun point défini)_"
    rows = [
        f"- **`{int(x) if x.is_integer() else x}`** → **`{int(y) if y.is_integer() else y}°`**"
        for x, y in sorted(pts, key=lambda p: p[0])
    ]
    return "\n".join(rows)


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


def _build_main_schema(hass: HomeAssistant, defaults: dict) -> vol.Schema:
    device_options = _get_jauge_device_options(hass)
    if device_options:
        device_field = selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=device_options,
                mode=selector.SelectSelectorMode.DROPDOWN,
            )
        )
    else:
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
                CONF_BATTERY_CAPACITY_MAH,
                default=defaults.get(CONF_BATTERY_CAPACITY_MAH, DEFAULT_BATTERY_CAPACITY_MAH),
            ): selector.NumberSelector(
                selector.NumberSelectorConfig(min=100, max=5000, step=50, mode="box", unit_of_measurement="mAh")
            ),
        }
    )


def _build_mapping_schema(default_val: float = 0, default_angle: int = 90) -> vol.Schema:
    return vol.Schema(
        {
            vol.Optional("point_value", default=default_val): selector.NumberSelector(
                selector.NumberSelectorConfig(step=0.1, mode="box")
            ),
            vol.Optional("point_angle", default=default_angle): selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=180, step=1, mode="slider", unit_of_measurement="°")
            ),
            vol.Required("action", default="test"): selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[
                        selector.SelectOptionDict(value="test", label="🎯 Tester l'angle en live sur le servo"),
                        selector.SelectOptionDict(value="add", label="➕ Ajouter / modifier ce point"),
                        selector.SelectOptionDict(value="delete", label="🗑️ Supprimer le point (par valeur)"),
                        selector.SelectOptionDict(value="save", label="✅ Enregistrer et terminer"),
                    ],
                    mode=selector.SelectSelectorMode.LIST,
                )
            ),
        }
    )


async def _handle_mapping_action(
    hass: HomeAssistant,
    device_id: str,
    points: list[tuple[float, float]],
    user_input: dict,
) -> tuple[bool, str | None]:
    """Process one interactive mapping step. Returns (done, error_key)."""
    action = user_input.get("action", "test")
    val = float(user_input.get("point_value", 0))
    angle = float(user_input.get("point_angle", 90))

    if action == "test":
        discovered = resolve_device_entities(hass, device_id)
        servo_eid = discovered.get("servo")
        if not servo_eid:
            return False, "no_servo_entity"
        await hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": servo_eid, "value": int(round(angle))},
            blocking=False,
        )
        return False, None

    if action == "add":
        points[:] = [(x, y) for x, y in points if x != val]
        points.append((val, angle))
        points.sort(key=lambda p: p[0])
        return False, None

    if action == "delete":
        points[:] = [(x, y) for x, y in points if x != val]
        return False, None

    if action == "save":
        if len(points) < 2:
            return False, "invalid_table"
        return True, None

    return False, None


class JaugeNrfConfigFlow(config_entries.ConfigFlow, domain=DOMAIN):
    VERSION = 1

    def __init__(self) -> None:
        self._data: dict = {}
        self._points: list[tuple[float, float]] = parse_table(DEFAULT_TABLE)

    async def async_step_user(self, user_input=None):
        errors = {}
        if user_input is not None:
            if "servo" not in resolve_device_entities(self.hass, user_input.get(CONF_DEVICE_ID, "")):
                errors[CONF_DEVICE_ID] = "no_servo_entity"
            else:
                self._data = dict(user_input)
                self._points = parse_table(DEFAULT_TABLE)
                return await self.async_step_mapping()
        return self.async_show_form(
            step_id="user", data_schema=_build_main_schema(self.hass, user_input or {}), errors=errors
        )

    async def async_step_mapping(self, user_input=None):
        errors = {}
        last_val = 0.0
        last_angle = 90
        if user_input is not None:
            last_val = float(user_input.get("point_value", 0))
            last_angle = int(round(float(user_input.get("point_angle", 90))))
            done, err = await _handle_mapping_action(
                self.hass, self._data[CONF_DEVICE_ID], self._points, user_input
            )
            if err:
                errors["base"] = err
            elif done:
                self._data[CONF_TABLE] = _format_table(self._points)
                return self.async_create_entry(title=self._data[CONF_NAME], data=self._data)

        return self.async_show_form(
            step_id="mapping",
            data_schema=_build_mapping_schema(last_val, last_angle),
            description_placeholders={"table_preview": _format_table_md(self._points)},
            errors=errors,
        )

    @staticmethod
    @callback
    def async_get_options_flow(config_entry):
        return JaugeNrfOptionsFlow(config_entry)


class JaugeNrfOptionsFlow(config_entries.OptionsFlow):
    def __init__(self, config_entry) -> None:
        self._entry = config_entry
        current = {**config_entry.data, **config_entry.options}
        self._data: dict = dict(current)
        self._points: list[tuple[float, float]] = parse_table(current.get(CONF_TABLE, DEFAULT_TABLE))

    async def async_step_init(self, user_input=None):
        errors = {}
        if user_input is not None:
            if "servo" not in resolve_device_entities(self.hass, user_input.get(CONF_DEVICE_ID, "")):
                errors[CONF_DEVICE_ID] = "no_servo_entity"
            else:
                self._data.update(user_input)
                return await self.async_step_mapping()
        return self.async_show_form(
            step_id="init", data_schema=_build_main_schema(self.hass, self._data), errors=errors
        )

    async def async_step_mapping(self, user_input=None):
        errors = {}
        last_val = 0.0
        last_angle = 90
        if user_input is not None:
            last_val = float(user_input.get("point_value", 0))
            last_angle = int(round(float(user_input.get("point_angle", 90))))
            done, err = await _handle_mapping_action(
                self.hass, self._data[CONF_DEVICE_ID], self._points, user_input
            )
            if err:
                errors["base"] = err
            elif done:
                self._data[CONF_TABLE] = _format_table(self._points)
                return self.async_create_entry(title="", data=self._data)

        return self.async_show_form(
            step_id="mapping",
            data_schema=_build_mapping_schema(last_val, last_angle),
            description_placeholders={"table_preview": _format_table_md(self._points)},
            errors=errors,
        )
