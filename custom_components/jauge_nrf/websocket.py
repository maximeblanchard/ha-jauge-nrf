"""WebSocket API for the Jauge NRF sidebar panel."""
from __future__ import annotations

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from .const import (
    CONF_BATTERY_CAPACITY_MAH,
    CONF_BUZZER_HIGH_ENABLED,
    CONF_BUZZER_HIGH_THRESHOLD,
    CONF_BUZZER_LOW_ENABLED,
    CONF_BUZZER_LOW_THRESHOLD,
    CONF_LDR_THRESHOLD,
    CONF_MIN_DELTA,
    CONF_TABLE,
    DOMAIN,
)
from .manager import JaugeNrfManager, format_table


def _get_manager(hass: HomeAssistant, entry_id: str) -> JaugeNrfManager | None:
    return hass.data.get(DOMAIN, {}).get(entry_id)


@callback
def async_register_websocket(hass: HomeAssistant) -> None:
    if hass.data.setdefault(DOMAIN, {}).get("ws_registered"):
        return
    websocket_api.async_register_command(hass, ws_list)
    websocket_api.async_register_command(hass, ws_save)
    websocket_api.async_register_command(hass, ws_test_servo)
    websocket_api.async_register_command(hass, ws_test_buzzer)
    websocket_api.async_register_command(hass, ws_force_sync)
    websocket_api.async_register_command(hass, ws_set_enabled)
    websocket_api.async_register_command(hass, ws_refresh_sensors)
    hass.data[DOMAIN]["ws_registered"] = True


@websocket_api.websocket_command({vol.Required("type"): "jauge_nrf/list"})
@callback
def ws_list(hass: HomeAssistant, connection, msg) -> None:
    domain_data = hass.data.get(DOMAIN, {})
    gauges = [
        mgr.to_dict()
        for k, mgr in domain_data.items()
        if isinstance(mgr, JaugeNrfManager)
    ]
    connection.send_result(msg["id"], {"gauges": gauges})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "jauge_nrf/save",
        vol.Required("entry_id"): str,
        vol.Optional("points"): list,
        vol.Optional(CONF_LDR_THRESHOLD): vol.Coerce(float),
        vol.Optional(CONF_MIN_DELTA): vol.Coerce(float),
        vol.Optional(CONF_BATTERY_CAPACITY_MAH): vol.Coerce(float),
        vol.Optional(CONF_BUZZER_LOW_ENABLED): bool,
        vol.Optional(CONF_BUZZER_LOW_THRESHOLD): vol.Coerce(float),
        vol.Optional(CONF_BUZZER_HIGH_ENABLED): bool,
        vol.Optional(CONF_BUZZER_HIGH_THRESHOLD): vol.Coerce(float),
    }
)
@websocket_api.async_response
async def ws_save(hass: HomeAssistant, connection, msg) -> None:
    mgr = _get_manager(hass, msg["entry_id"])
    if not mgr:
        connection.send_error(msg["id"], "not_found", "Jauge introuvable")
        return

    updates = {}
    if "points" in msg:
        pts = [(float(p["value"]), float(p["angle"])) for p in msg["points"]]
        if len(pts) < 2:
            connection.send_error(msg["id"], "invalid_table", "Il faut au moins 2 points")
            return
        updates[CONF_TABLE] = format_table(pts)

    for k in (
        CONF_LDR_THRESHOLD,
        CONF_MIN_DELTA,
        CONF_BATTERY_CAPACITY_MAH,
        CONF_BUZZER_LOW_ENABLED,
        CONF_BUZZER_LOW_THRESHOLD,
        CONF_BUZZER_HIGH_ENABLED,
        CONF_BUZZER_HIGH_THRESHOLD,
    ):
        if k in msg:
            updates[k] = msg[k]

    await mgr.async_save_options(updates)
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "jauge_nrf/test_servo",
        vol.Required("entry_id"): str,
        vol.Required("angle"): vol.Coerce(float),
    }
)
@websocket_api.async_response
async def ws_test_servo(hass: HomeAssistant, connection, msg) -> None:
    mgr = _get_manager(hass, msg["entry_id"])
    if not mgr:
        connection.send_error(msg["id"], "not_found", "Jauge introuvable")
        return
    await mgr.async_test_servo(int(round(msg["angle"])))
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "jauge_nrf/test_buzzer",
        vol.Required("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_test_buzzer(hass: HomeAssistant, connection, msg) -> None:
    mgr = _get_manager(hass, msg["entry_id"])
    if not mgr:
        connection.send_error(msg["id"], "not_found", "Jauge introuvable")
        return
    await mgr.async_test_buzzer()
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "jauge_nrf/force_sync",
        vol.Required("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_force_sync(hass: HomeAssistant, connection, msg) -> None:
    mgr = _get_manager(hass, msg["entry_id"])
    if not mgr:
        connection.send_error(msg["id"], "not_found", "Jauge introuvable")
        return
    await mgr.async_force_sync()
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "jauge_nrf/set_enabled",
        vol.Required("entry_id"): str,
        vol.Required("enabled"): bool,
    }
)
@websocket_api.async_response
async def ws_set_enabled(hass: HomeAssistant, connection, msg) -> None:
    mgr = _get_manager(hass, msg["entry_id"])
    if not mgr:
        connection.send_error(msg["id"], "not_found", "Jauge introuvable")
        return
    await mgr.async_set_enabled(msg["enabled"])
    connection.send_result(msg["id"], {"ok": True})


@websocket_api.websocket_command(
    {
        vol.Required("type"): "jauge_nrf/refresh_sensors",
        vol.Required("entry_id"): str,
    }
)
@websocket_api.async_response
async def ws_refresh_sensors(hass: HomeAssistant, connection, msg) -> None:
    mgr = _get_manager(hass, msg["entry_id"])
    if not mgr:
        connection.send_error(msg["id"], "not_found", "Jauge introuvable")
        return
    await mgr.async_refresh_device_sensors()
    connection.send_result(msg["id"], {"ok": True})
