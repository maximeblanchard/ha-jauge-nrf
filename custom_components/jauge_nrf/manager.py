"""Table interpolation, device auto-discovery, buzzer threshold alerts & battery life estimator."""
from __future__ import annotations

import logging
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.network import NoURLAvailableError, get_url
from homeassistant.helpers.storage import Store

from .const import (
    CONF_BATTERY_CAPACITY_MAH,
    CONF_BUZZER_HIGH_ENABLED,
    CONF_BUZZER_HIGH_THRESHOLD,
    CONF_BUZZER_LOW_ENABLED,
    CONF_BUZZER_LOW_THRESHOLD,
    CONF_DEVICE_ID,
    CONF_LDR_THRESHOLD,
    CONF_MIN_DELTA,
    CONF_NAME,
    CONF_SERVO_CURRENT_MA,
    CONF_SLEEP_CURRENT_UA,
    CONF_SOURCE_ENTITY,
    CONF_TABLE,
    DEFAULT_BATTERY_CAPACITY_MAH,
    DEFAULT_BUZZER_HIGH_ENABLED,
    DEFAULT_BUZZER_HIGH_THRESHOLD,
    DEFAULT_BUZZER_LOW_ENABLED,
    DEFAULT_BUZZER_LOW_THRESHOLD,
    DEFAULT_LDR_THRESHOLD,
    DEFAULT_MIN_DELTA,
    DEFAULT_SERVO_CURRENT_MA,
    DEFAULT_SLEEP_CURRENT_UA,
    DEFAULT_TABLE,
    DOMAIN,
)

_LOGGER = logging.getLogger(__name__)
STORAGE_VERSION = 1


def parse_table(raw: str) -> list[tuple[float, float]]:
    """Parse 'value:angle, value:angle' into a sorted list of (value, angle) tuples."""
    pts: list[tuple[float, float]] = []
    for chunk in raw.replace("\n", ",").split(","):
        chunk = chunk.strip()
        if not chunk or ":" not in chunk:
            continue
        x_s, y_s = chunk.split(":", 1)
        try:
            pts.append((float(x_s.strip()), float(y_s.strip())))
        except ValueError:
            continue
    pts.sort(key=lambda p: p[0])
    return pts


def format_table(pts: list[tuple[float, float]]) -> str:
    return ", ".join(
        f"{int(x) if float(x).is_integer() else x}:{int(y) if float(y).is_integer() else y}"
        for x, y in sorted(pts, key=lambda p: p[0])
    )


def interpolate(value: float, pts: list[tuple[float, float]]) -> int:
    """Linearly interpolate value -> servo angle (clamped 0..180)."""
    if not pts:
        return 90
    if value <= pts[0][0]:
        angle = pts[0][1]
    elif value >= pts[-1][0]:
        angle = pts[-1][1]
    else:
        angle = pts[-1][1]
        for i in range(len(pts) - 1):
            x0, y0 = pts[i]
            x1, y1 = pts[i + 1]
            if x0 <= value <= x1:
                angle = y1 if x1 == x0 else y0 + (value - x0) * (y1 - y0) / (x1 - x0)
                break
    return int(round(max(0.0, min(180.0, angle))))


def resolve_device_entities(hass: HomeAssistant, device_id: str) -> dict[str, str]:
    """Auto-discover servo, ldr, battery, voltage, buzzer entities belonging to a Jauge NRF device."""
    found: dict[str, str] = {}
    if not device_id:
        return found
    ent_reg = er.async_get(hass)
    for entry in er.async_entries_for_device(ent_reg, device_id):
        eid = entry.entity_id
        if entry.domain == "number" and ("servo_position" in eid or "servo" in eid):
            found["servo"] = eid
        elif entry.domain == "sensor" and eid.endswith("_ldr"):
            found["ldr"] = eid
        elif entry.domain == "sensor" and eid.endswith("_battery"):
            found["battery"] = eid
        elif entry.domain == "sensor" and eid.endswith("_voltage"):
            found["voltage"] = eid
        elif entry.domain == "switch" and eid.endswith("_buzzer"):
            found["buzzer"] = eid
        elif entry.domain == "select" and eid.endswith("_refresh"):
            found["refresh"] = eid
    return found


def estimate_move_duration_s(delta_deg: int) -> float:
    """Match firmware adaptive timing (espjaugeIDF formula in board_hw.c)."""
    boost_s = 0.15
    stiction_s = 0.22 if delta_deg < 10 else 0.0
    hold_ms = min(1200, max(400, 400 + delta_deg * 8))
    return boost_s + stiction_s + (hold_ms / 1000.0)


def build_device_info(hass: HomeAssistant, entry_id: str, name: str) -> dict[str, Any]:
    """Build shared DeviceInfo with safe absolute configuration_url pointing to the gauge tab."""
    info: dict[str, Any] = {
        "identifiers": {(DOMAIN, entry_id)},
        "name": name,
        "manufacturer": "Melchioland",
        "model": "Jauge NRF",
    }
    try:
        base_url = get_url(hass, prefer_external=True)
        info["configuration_url"] = f"{base_url}/jauges-nrf?entry={entry_id}"
    except NoURLAvailableError:
        pass
    return info


class JaugeNrfManager:
    """Tracks source sensor & Jauge NRF device, handles night pause, buzzer thresholds and battery projection."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.enabled: bool = True
        self.dark_paused: bool = False
        self.target_angle: int | None = None
        self.last_sent_angle: int | None = None
        self.source_value: float | None = None
        self.ldr_value: float | None = None
        self.battery_pct: float | None = None
        self.battery_mv: float | None = None

        # Auto-discovered entities from the selected device
        self.servo_entity: str = ""
        self.ldr_entity: str = ""
        self.battery_entity: str = ""
        self.voltage_entity: str = ""
        self.buzzer_entity: str = ""
        self.refresh_entity: str = ""

        # Edge-detection state for buzzer thresholds
        self._prev_low_active: bool = False
        self._prev_high_active: bool = False

        # Persistent telemetry for battery life projection
        self._store: Store = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
        self._move_events: list[tuple[float, float]] = []
        self._move_total: int = 0
        self._bat_history: list[tuple[float, float]] = []

        # Computed projection
        self.est_days: float | None = None
        self.est_method: str = "physique"
        self.moves_24h: int = 0
        self.est_sleep_mah_day: float = 0.0
        self.est_servo_mah_day: float = 0.0
        self.hist_pct_per_day: float | None = None

        self._unsub: Any = None
        self._listeners: list[Any] = []

    def _cfg(self, key: str, default: Any = None) -> Any:
        if key in self.entry.options:
            return self.entry.options[key]
        return self.entry.data.get(key, default)

    @property
    def name(self) -> str:
        return self._cfg(CONF_NAME, "Jauge NRF")

    @property
    def source_entity(self) -> str:
        return self._cfg(CONF_SOURCE_ENTITY, "")

    @property
    def device_id(self) -> str:
        return self._cfg(CONF_DEVICE_ID, "")

    @property
    def ldr_threshold(self) -> float:
        return float(self._cfg(CONF_LDR_THRESHOLD, DEFAULT_LDR_THRESHOLD))

    @property
    def min_delta(self) -> float:
        return float(self._cfg(CONF_MIN_DELTA, DEFAULT_MIN_DELTA))

    @property
    def battery_capacity_mah(self) -> float:
        return float(self._cfg(CONF_BATTERY_CAPACITY_MAH, DEFAULT_BATTERY_CAPACITY_MAH))

    @property
    def sleep_current_ua(self) -> float:
        return float(self._cfg(CONF_SLEEP_CURRENT_UA, DEFAULT_SLEEP_CURRENT_UA))

    @property
    def servo_current_ma(self) -> float:
        return float(self._cfg(CONF_SERVO_CURRENT_MA, DEFAULT_SERVO_CURRENT_MA))

    @property
    def buzzer_low_enabled(self) -> bool:
        return bool(self._cfg(CONF_BUZZER_LOW_ENABLED, DEFAULT_BUZZER_LOW_ENABLED))

    @property
    def buzzer_low_threshold(self) -> float:
        return float(self._cfg(CONF_BUZZER_LOW_THRESHOLD, DEFAULT_BUZZER_LOW_THRESHOLD))

    @property
    def buzzer_high_enabled(self) -> bool:
        return bool(self._cfg(CONF_BUZZER_HIGH_ENABLED, DEFAULT_BUZZER_HIGH_ENABLED))

    @property
    def buzzer_high_threshold(self) -> float:
        return float(self._cfg(CONF_BUZZER_HIGH_THRESHOLD, DEFAULT_BUZZER_HIGH_THRESHOLD))

    @property
    def table(self) -> list[tuple[float, float]]:
        return parse_table(self._cfg(CONF_TABLE, DEFAULT_TABLE))

    def add_listener(self, cb: Any) -> Any:
        self._listeners.append(cb)
        return lambda: self._listeners.remove(cb) if cb in self._listeners else None

    def _notify(self) -> None:
        for cb in list(self._listeners):
            cb()

    async def async_start(self) -> None:
        data = await self._store.async_load()
        if isinstance(data, dict):
            self._move_events = [(float(t), float(d)) for t, d in data.get("moves", [])]
            self._move_total = int(data.get("move_total", len(self._move_events)))
            self._bat_history = [(float(t), float(p)) for t, p in data.get("bat_history", [])]

        discovered = resolve_device_entities(self.hass, self.device_id)
        self.servo_entity = discovered.get("servo", "")
        self.ldr_entity = discovered.get("ldr", "")
        self.battery_entity = discovered.get("battery", "")
        self.voltage_entity = discovered.get("voltage", "")
        self.buzzer_entity = discovered.get("buzzer", "")
        self.refresh_entity = discovered.get("refresh", "")

        # Seed edge-detection state without beeping on startup
        self._read_inputs()
        if self.source_value is not None:
            self._prev_low_active = self.source_value < self.buzzer_low_threshold
            self._prev_high_active = self.source_value > self.buzzer_high_threshold

        watched = [
            e for e in (self.source_entity, self.ldr_entity, self.battery_entity, self.voltage_entity) if e
        ]
        if watched:
            self._unsub = async_track_state_change_event(
                self.hass, watched, self._async_on_state_change
            )
        await self._async_evaluate(force_send=False, woke_from_dark=False)

    async def async_stop(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None
        await self._async_save_stats()

    async def _async_save_stats(self) -> None:
        now = time.time()
        self._move_events = [(t, d) for t, d in self._move_events if now - t < 7 * 86400]
        self._bat_history = [(t, p) for t, p in self._bat_history if now - t < 30 * 86400]
        await self._store.async_save({
            "moves": self._move_events[-5000:],
            "move_total": self._move_total,
            "bat_history": self._bat_history[-2000:],
        })

    @callback
    def _async_on_state_change(self, event: Event) -> None:
        entity_id = event.data.get("entity_id")
        self.hass.async_create_task(self._async_handle_change(entity_id))

    async def _async_handle_change(self, entity_id: str | None) -> None:
        was_dark = self.dark_paused
        self._read_inputs()
        now_dark = self._is_dark()
        woke_from_dark = was_dark and not now_dark and entity_id == self.ldr_entity
        if entity_id == self.battery_entity and self.battery_pct is not None:
            self._record_battery(self.battery_pct)
        if entity_id == self.source_entity:
            await self._async_check_buzzer_thresholds()
        await self._async_evaluate(force_send=False, woke_from_dark=woke_from_dark)

    async def _async_check_buzzer_thresholds(self) -> None:
        if self.source_value is None:
            return
        low_now = self.source_value < self.buzzer_low_threshold
        high_now = self.source_value > self.buzzer_high_threshold

        crossed_low = self.buzzer_low_enabled and low_now and not self._prev_low_active
        crossed_high = self.buzzer_high_enabled and high_now and not self._prev_high_active

        self._prev_low_active = low_now
        self._prev_high_active = high_now

        if (crossed_low or crossed_high) and self.enabled and not self.dark_paused and self.buzzer_entity:
            _LOGGER.info(
                "[%s] Buzzer threshold crossed (val=%s, low=%s, high=%s)",
                self.name, self.source_value, crossed_low, crossed_high,
            )
            await self.async_test_buzzer()

    def _read_float(self, entity_id: str) -> float | None:
        if not entity_id:
            return None
        state = self.hass.states.get(entity_id)
        if state is None or state.state in (STATE_UNKNOWN, STATE_UNAVAILABLE, ""):
            return None
        try:
            return float(state.state)
        except ValueError:
            return None

    def _read_inputs(self) -> None:
        self.source_value = self._read_float(self.source_entity)
        self.ldr_value = self._read_float(self.ldr_entity)
        self.battery_pct = self._read_float(self.battery_entity)
        self.battery_mv = self._read_float(self.voltage_entity)

    def _record_battery(self, pct: float) -> None:
        now = time.time()
        if self._bat_history:
            last_t, last_p = self._bat_history[-1]
            if now - last_t < 900 and pct == last_p:
                return
        self._bat_history.append((now, pct))

    def _is_dark(self) -> bool:
        if not self.ldr_entity or self.ldr_value is None:
            return False
        return self.ldr_value < self.ldr_threshold

    def _update_battery_projection(self) -> None:
        now = time.time()
        recent_24h = [(t, d) for t, d in self._move_events if now - t <= 86400]
        self.moves_24h = len(recent_24h)
        self.est_sleep_mah_day = (self.sleep_current_ua / 1000.0) * 24.0

        if recent_24h:
            total_s = sum(d for _, d in recent_24h)
            span_s = max(3600.0, min(86400.0, now - recent_24h[0][0]))
            servo_s_per_day = total_s * (86400.0 / span_s)
            self.est_servo_mah_day = self.servo_current_ma * (servo_s_per_day / 3600.0)
        else:
            self.est_servo_mah_day = 0.0

        total_mah_day = self.est_sleep_mah_day + self.est_servo_mah_day
        pct = self.battery_pct if self.battery_pct is not None else 100.0
        remaining_mah = self.battery_capacity_mah * (max(0.0, min(100.0, pct)) / 100.0)
        phys_days = (remaining_mah / total_mah_day) if total_mah_day > 0 else None

        hist_days = None
        self.hist_pct_per_day = None
        if len(self._bat_history) >= 2:
            t0, p0 = self._bat_history[0]
            t1, p1 = self._bat_history[-1]
            dt_days = (t1 - t0) / 86400.0
            dp = p0 - p1
            if dt_days >= 1.0 and dp >= 3.0:
                self.hist_pct_per_day = round(dp / dt_days, 3)
                hist_days = pct / (dp / dt_days)

        if hist_days is not None and phys_days is not None:
            self.est_days = round(0.6 * hist_days + 0.4 * phys_days, 1)
            self.est_method = "hybride"
        elif hist_days is not None:
            self.est_days = round(hist_days, 1)
            self.est_method = "historique"
        elif phys_days is not None:
            self.est_days = round(phys_days, 1)
            self.est_method = "physique"
        else:
            self.est_days = None
            self.est_method = "indisponible"

    async def _async_evaluate(self, force_send: bool, woke_from_dark: bool) -> None:
        self._read_inputs()
        if self.battery_pct is not None and not self._bat_history:
            self._record_battery(self.battery_pct)
        self.dark_paused = self._is_dark()

        if self.source_value is not None:
            self.target_angle = interpolate(self.source_value, self.table)

        should_send = False
        if self.target_angle is not None and self.servo_entity:
            if force_send:
                should_send = True
            elif self.enabled and not self.dark_paused:
                if woke_from_dark or self.last_sent_angle is None:
                    should_send = True
                elif abs(self.target_angle - self.last_sent_angle) >= self.min_delta:
                    should_send = True

        if should_send and self.target_angle is not None:
            delta = (
                abs(self.target_angle - self.last_sent_angle)
                if self.last_sent_angle is not None
                else 90
            )
            await self._async_send_servo(self.target_angle, delta)

        self._update_battery_projection()
        self._notify()

    async def _async_send_servo(self, angle: int, delta: int) -> None:
        dur_s = estimate_move_duration_s(delta)
        self._move_events.append((time.time(), dur_s))
        self._move_total += 1
        await self.hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": self.servo_entity, "value": angle},
            blocking=False,
        )
        self.last_sent_angle = angle
        if self._move_total % 5 == 0:
            await self._async_save_stats()

    async def async_test_servo(self, angle: int) -> None:
        if not self.servo_entity:
            return
        angle = max(0, min(180, int(round(angle))))
        await self.hass.services.async_call(
            "number",
            "set_value",
            {"entity_id": self.servo_entity, "value": angle},
            blocking=False,
        )
        self.last_sent_angle = angle
        self._notify()

    async def async_test_buzzer(self) -> None:
        if not self.buzzer_entity:
            return
        await self.hass.services.async_call(
            "switch",
            "turn_on",
            {"entity_id": self.buzzer_entity},
            blocking=False,
        )

    async def async_refresh_device_sensors(self) -> None:
        """Trigger fresh on-device ADC measurement (LDR + battery) via Z2M refresh entity."""
        if not self.refresh_entity:
            return
        await self.hass.services.async_call(
            "select",
            "select_option",
            {"entity_id": self.refresh_entity, "option": "refresh"},
            blocking=False,
        )

    async def async_set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        await self._async_evaluate(force_send=False, woke_from_dark=enabled)

    async def async_force_sync(self) -> None:
        await self._async_evaluate(force_send=True, woke_from_dark=False)

    async def async_save_options(self, updates: dict[str, Any]) -> None:
        merged = {**self.entry.data, **self.entry.options, **updates}
        self.hass.config_entries.async_update_entry(self.entry, options=merged)

    def to_dict(self) -> dict[str, Any]:
        return {
            "entry_id": self.entry.entry_id,
            "name": self.name,
            "enabled": self.enabled,
            "dark_paused": self.dark_paused,
            "source_entity": self.source_entity,
            "source_value": self.source_value,
            "target_angle": self.target_angle,
            "last_sent_angle": self.last_sent_angle,
            "ldr_value": self.ldr_value,
            "ldr_threshold": self.ldr_threshold,
            "min_delta": self.min_delta,
            "battery_pct": self.battery_pct,
            "battery_mv": self.battery_mv,
            "battery_capacity_mah": self.battery_capacity_mah,
            "est_days": self.est_days,
            "est_method": self.est_method,
            "moves_24h": self.moves_24h,
            "est_sleep_mah_day": round(self.est_sleep_mah_day, 2),
            "est_servo_mah_day": round(self.est_servo_mah_day, 2),
            "hist_pct_per_day": self.hist_pct_per_day,
            "buzzer_entity": self.buzzer_entity,
            "buzzer_low_enabled": self.buzzer_low_enabled,
            "buzzer_low_threshold": self.buzzer_low_threshold,
            "buzzer_high_enabled": self.buzzer_high_enabled,
            "buzzer_high_threshold": self.buzzer_high_threshold,
            "points": [{"value": x, "angle": y} for x, y in self.table],
        }
