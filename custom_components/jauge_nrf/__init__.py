"""Jauge NRF Home Assistant integration."""
from __future__ import annotations

from pathlib import Path

from homeassistant.components import frontend
from homeassistant.components.http import StaticPathConfig
from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant

from .const import DOMAIN, PANEL_COMPONENT_NAME, PANEL_URL_PATH, PLATFORMS, STATIC_URL_BASE
from .manager import JaugeNrfManager
from .websocket import async_register_websocket


async def _async_ensure_panel(hass: HomeAssistant) -> None:
    domain_data = hass.data.setdefault(DOMAIN, {})
    async_register_websocket(hass)

    if domain_data.get("panel_registered"):
        return

    frontend_dir = Path(__file__).parent / "frontend"
    if getattr(hass, "http", None) is not None and frontend_dir.is_dir():
        await hass.http.async_register_static_paths(
            [StaticPathConfig(STATIC_URL_BASE, str(frontend_dir), cache_headers=False)]
        )
        frontend.async_register_built_in_panel(
            hass,
            component_name="custom",
            sidebar_title="Jauges NRF",
            sidebar_icon="mdi:gauge",
            frontend_url_path=PANEL_URL_PATH,
            config={
                "_panel_custom": {
                    "name": PANEL_COMPONENT_NAME,
                    "embed_iframe": False,
                    "module_url": f"{STATIC_URL_BASE}/jauge-nrf-panel.js?v=1.2.1",
                }
            },
            require_admin=False,
        )
        domain_data["panel_registered"] = True


async def async_setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    await _async_ensure_panel(hass)
    manager = JaugeNrfManager(hass, entry)
    hass.data.setdefault(DOMAIN, {})[entry.entry_id] = manager
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    await manager.async_start()
    entry.async_on_unload(entry.add_update_listener(_async_reload))
    return True


async def _async_reload(hass: HomeAssistant, entry: ConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)


async def async_unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    manager: JaugeNrfManager = hass.data[DOMAIN].pop(entry.entry_id)
    await manager.async_stop()
    return await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
