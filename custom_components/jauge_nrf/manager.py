"""Table interpolation, device auto-discovery, sync logic & battery life estimator for Jauge NRF."""
from __future__ import annotations

import logging
import time
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.helpers.event import async_track_state_change_event
from homeassistant.helpers.storage import Store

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
    return found


def estimate_move_duration_s(delta_deg: int) -> float:
    """Match firmware adaptive timing (espjaugeIDF formula in board_hw.c)."""
    boost_s = 0.15
    stiction_s = 0.22 if delta_deg < 10 else 0.0
    hold_ms = min(1200, max(400, 400 + delta_deg * 8))
    return boost_s + stiction_s + (hold_ms / 1000.0)


class JaugeNrfManager:
    """Tracks source sensor & Jauge NRF device, handles night pause and battery life projection."""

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

        # Persistent telemetry for battery life projection
        self._store: Store = Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry.entry_id}")
        self._move_events: list[tuple[float, float]] = []  # (timestamp, duration_s)
        self._move_total: int = 0
        self._bat_history: list[tuple[float, float]] = []  # (timestamp, battery_pct)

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
    def table(self) -> list[tuple[float, float]]:
        return parse_table(self._cfg(CONF_TABLE, DEFAULT_TABLE))

    def add_listener(self, cb: Any) -> Any:
        self._listeners.append(cb)
        return lambda: self._listeners.remove(cb) if cb in self._listeners else None

    def _notify(self) -> None:
        for cb in list(self._listeners):
            cb()

    async def async_start(self) -> None:
        # Load persistent movement & battery history
        data = await self._store.async_load()
        if isinstance(data, dict):
            self._move_events = [(float(t), float(d)) for t, d in data.get("moves", [])]
            self._move_total = int(data.get("move_total", len(self._move_events)))
            self._bat_history = [(float(t), float(p)) for t, p in data.get("bat_history", [])]

        # Auto-discover child entities from the selected device
        discovered = resolve_device_entities(self.hass, self.device_id)
        self.servo_entity = discovered.get("servo", "")
        self.ldr_entity = discovered.get("ldr", "")
        self.battery_entity = discovered.get("battery", "")
        self.voltage_entity = discovered.get("voltage", "")

        _LOGGER.info(
            "[%s] Auto-discovered device %s -> servo=%s ldr=%s bat=%s volt=%s",
            self.name, self.device_id, self.servo_entity, self.ldr_entity,
            self.battery_entity, self.voltage_entity,
        )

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
        # Keep 7 days of moves & 30 days of battery history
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
        await self._async_evaluate(force_send=False, woke_from_dark=woke_from_dark)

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
        # Throttle to at most one point every 15 min unless value dropped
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

        # Sleep consumption (mAh/day)
        self.est_sleep_mah_day = (self.sleep_current_ua / 1000.0) * 24.0

        # Servo consumption (mAh/day) from observed movement durations
        if recent_24h:
            total_s = sum(d for _, d in recent_24h)
            # If history spans less than 24h, extrapolate gently using at least 1h window
            span_s = max(3600.0, min(86400.0, now - recent_24h[0][0]))
            servo_s_per_day = total_s * (86400.0 / span_s)
            self.est_servo_mah_day = self.servo_current_ma * (servo_s_per_day / 3600.0)
        else:
            self.est_servo_mah_day = 0.0

        total_mah_day = self.est_sleep_mah_day + self.est_servo_mah_day
        pct = self.battery_pct if self.battery_pct is not None else 100.0
        remaining_mah = self.battery_capacity_mah * (max(0.0, min(100.0, pct)) / 100.0)
        phys_days = (remaining_mah / total_mah_day) if total_mah_day > 0 else None

        # Historical discharge rate from battery % history (needs >= 24h & >= 3% drop)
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
        # Save periodically (every 5 moves) to limit SD/SSD wear
        if self._move_total % 5 == 0:
            await self._async_save_stats()

    async def async_set_enabled(self, enabled: bool) -> None:
        self.enabled = enabled
        await self._async_evaluate(force_send=False, woke_from_dark=enabled)

    async def async_force_sync(self) -> None:
        await self._async_evaluate(force_send=True, woke_from_dark=False)
