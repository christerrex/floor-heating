"""Control of a mixing valve (shunt) that supplies the floor heating.

All durations are measured with a monotonic clock, so that a corrected system clock
can neither lengthen a motor pulse nor lock the valve.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta
from enum import StrEnum
import logging
import math
import time
from typing import Any

from homeassistant.components.climate import HVACAction
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import (
    ATTR_ENTITY_ID,
    EVENT_HOMEASSISTANT_STOP,
    STATE_OFF,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er, issue_registry as ir
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CLOSE_RELAY,
    CONF_CURVE_BASE,
    CONF_CURVE_SLOPE,
    CONF_DEADBAND,
    CONF_EXERCISE_DAYS,
    CONF_HEAT_SOURCE,
    CONF_HEATING_LIMIT,
    CONF_INDOOR_INFLUENCE,
    CONF_INDOOR_SENSOR,
    CONF_INDOOR_TARGET,
    CONF_MAX_BOOST,
    CONF_MAX_WATER,
    CONF_MIN_WATER,
    CONF_MOTOR_COVER,
    CONF_OPEN_RELAY,
    CONF_OPEN_ROOMS,
    CONF_OUTDOOR_HOURS,
    CONF_OUTDOOR_SENSOR,
    CONF_PUMP,
    CONF_RUNNING_SECONDS,
    CONF_SETTLE_SECONDS,
    CONF_SHELLY_SCRIPT,
    CONF_SOURCE_WAIT_MINUTES,
    CONF_THERMOSTATS,
    CONF_WATER_FAILSAFE,
    CONF_WATER_SENSOR,
    DOMAIN,
    EXERCISE_TIME,
    FAILSAFE_CLOSED,
    ISSUE_MOTOR,
    ISSUE_OVERHEATED,
    ISSUE_SCRIPT,
    PLAUSIBLE_TEMPERATURES,
    PLAUSIBLE_WATER,
    SHUNT_DEFAULTS,
    SHUNT_TICK,
)
from .controller import FloorHeatingController
from .mixing import MAX_PULSE, HeatingCurve, HeatSourceControl, MixingControl
from .readings import read_temperature
from .shelly_failsafe import BEAT_SECONDS, FAILURES_BEFORE_ISSUE, ShellyFailsafe

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
SAVE_DELAY = 10
SAVE_SECONDS = 1800

# How long a missing water sensor is tolerated before the failsafe mode applies.
WATER_GRACE = 120
# The sensor must report something while the valve makes this much of its travel.
SILENT_TRAVEL = 0.5
# A silent sensor gets a new chance after this time.
SILENT_RETRY = 3600
# Used when the outdoor temperature has never been known.
DEFAULT_OUTDOOR = 0.0
# The failsafe script does not know the weather. After a day without Home Assistant, it
# uses the water temperature for this outdoor temperature.
FAILSAFE_OUTDOOR = 0.0
# Time from a thermostat or the pump starts until water reaches the sensor.
FLOW_DELAY = 120
# How long the pump continues without heat demand.
PUMP_OVERRUN = 120
# Above the highest water temperature: close completely, and stop the pump.
CLOSE_MARGIN = 2.0
PUMP_MARGIN = 5.0
# A closed valve that still gives too hot water for this long is a fault.
OVERHEAT_SECONDS = 600
# Outdoor temperatures this much (°C) below the heating limit start the heating.
LIMIT_HYSTERESIS = 1.0
# Summer or heating season is decided by an average over this many hours, so that a cool
# night in summer does not start the heating.
SEASON_HOURS = 24.0
# An actuator must answer within this time.
CALL_TIMEOUT = 10
# Failed attempts to stop the motor before the user is told.
STOP_ATTEMPTS = 3
# The relays and the motor rest at least this long between two pulses.
PULSE_PAUSE = 2
# The reported state of the motor may be this old.
STATE_DELAY = 5
# A room that needs the valve open for more than this part of the time gets warmer
# water, up to the highest boost when it needs the valve open all the time ...
BOOST_START = 0.8
# ... and the boost changes slowly, with this time constant in hours.
BOOST_HOURS = 1.0
# Part of the travel that a resting valve is opened to keep it from seizing. Little
# enough to let through almost no hot water before it is closed again.
EXERCISE_TRAVEL = 0.2
# Time between commands to a pump that does not follow.
PUMP_RETRY = 60


class ShuntStatus(StrEnum):
    """What the shunt control is doing."""

    OFF = "off"
    NO_HEATING_NEEDED = "no_heating_needed"
    EXERCISE = "exercise"
    CALIBRATING = "calibrating"
    WAITING_FOR_FLOW = "waiting_for_flow"
    REGULATING = "regulating"
    WAITING_FOR_HEAT = "waiting_for_heat"
    TOO_HOT = "too_hot"
    SENSOR_FAULT = "sensor_fault"
    MOTOR_FAULT = "motor_fault"


def get_shunt_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """Return the storage of a shunt."""
    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}")


def _average(
    average: float | None, value: float, hours: float, constant: float
) -> float:
    """Return a moving average with a time constant in hours."""
    if average is None or constant <= 0:
        return value
    return average + (1 - math.exp(-hours / constant)) * (value - average)


class ShuntController:
    """Keep the water at the temperature of the heating curve."""

    model = "Mixing valve control"

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        """Initialise from the config entry options."""
        self.hass = hass
        self.entry = entry
        options = {**SHUNT_DEFAULTS, **entry.options}
        self._water_sensor: str = options[CONF_WATER_SENSOR]
        self._outdoor_sensor: str = options[CONF_OUTDOOR_SENSOR]
        self._indoor_sensor: str | None = options.get(CONF_INDOOR_SENSOR)
        self._cover: str | None = options.get(CONF_MOTOR_COVER)
        self._open_relay: str | None = options.get(CONF_OPEN_RELAY)
        self._close_relay: str | None = options.get(CONF_CLOSE_RELAY)
        self._pump: str | None = options.get(CONF_PUMP)
        self._thermostats: list[str] = options.get(CONF_THERMOSTATS) or []
        # Water also flows through rooms that no thermostat closes.
        self._open_rooms: bool = options[CONF_OPEN_ROOMS]
        self._max_boost: float = options[CONF_MAX_BOOST]
        self.boost = 0.0
        self._circulating = False
        self._failsafe_closed = options[CONF_WATER_FAILSAFE] == FAILSAFE_CLOSED
        self._outdoor_hours: float = options[CONF_OUTDOOR_HOURS]
        self._heating_limit: float = options[CONF_HEATING_LIMIT]
        self.curve = HeatingCurve(
            base=options[CONF_CURVE_BASE],
            slope=options[CONF_CURVE_SLOPE],
            minimum=options[CONF_MIN_WATER],
            maximum=options[CONF_MAX_WATER],
            indoor_target=options[CONF_INDOOR_TARGET],
            influence=options[CONF_INDOOR_INFLUENCE] / 100,
        )
        self.control = MixingControl(
            running=options[CONF_RUNNING_SECONDS],
            settle=options[CONF_SETTLE_SECONDS],
            deadband=options[CONF_DEADBAND],
        )
        self._heat_source: str | None = options.get(CONF_HEAT_SOURCE)
        self.source = HeatSourceControl(
            self.control, options[CONF_SOURCE_WAIT_MINUTES] * 60
        )

        # The script on the Shelly, and whether it may still be there when not wanted.
        self._script_wanted: bool = options[CONF_SHELLY_SCRIPT]
        self._script_installed = False
        self.failsafe = ShellyFailsafe(hass, options)
        self._beat_at = -math.inf
        self._beating = False
        self._running: float = options[CONF_RUNNING_SECONDS]

        # When the valve and the pump last ran. Weeks may pass and Home Assistant may
        # be restarted, so the real time is used here.
        self._exercise_interval = timedelta(days=options[CONF_EXERCISE_DAYS])
        self._valve_ran = self._pump_ran = dt_util.utcnow()
        self._pump_exercise_until: float | None = None

        now = time.monotonic()
        self.enabled = True
        self.status = ShuntStatus.CALIBRATING
        self.water: float | None = None
        self.outdoor: float | None = None
        self.indoor: float | None = None
        self._water_known = now
        self._last_report: datetime | None = None
        self._travel_since_report = 0.0
        self._silent_at: float | None = None
        self._evaluated = now
        self._heating_season = True
        self.outdoor_day: float | None = None
        self._season_hours = SEASON_HOURS
        self._flow_since: float | None = None
        self._demand_at = -math.inf
        self._pump_wanted: bool | None = None
        self._pump_commanded = -math.inf
        self._hot_since: float | None = None

        self._pulse = 0.0  # Seconds of the movement in progress, 0 for none
        self._started: float | None = None
        self._cancel_pulse: CALLBACK_TYPE | None = None
        self._pulse_ended = -math.inf
        self._stop_failures = 0
        self._stop_in_progress = False
        self._stopping = False

        self._issues: set[str] = set()
        self._saved = now
        self._store = get_shunt_store(hass, entry.entry_id)
        self._listeners: list[CALLBACK_TYPE] = []
        self._unsubscribe: list[CALLBACK_TYPE] = []

    # Life cycle

    async def async_start(self) -> None:
        """Restore state, make sure that the motor stands still and start."""
        if (data := await self._store.async_load()) is not None:
            self._restore(data)
        await self._async_stop_motor()
        self._pulse_ended = time.monotonic()
        # Until the next orderly stop, a stored position is not to be trusted.
        await self._store.async_save(self._data(clean=False))
        self._unsubscribe = [
            async_track_time_interval(self.hass, self._async_tick, SHUNT_TICK),
            self.hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, self._async_ha_stop),
        ]
        self.evaluate()

    @callback
    def async_cancel(self) -> None:
        """Stop all timers and listeners."""
        self._stopping = True
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        self._unsubscribe = []
        for issue in list(self._issues):
            self._clear_issue(issue)

    async def async_stop(self) -> None:
        """Stop the motor and remember the position."""
        self.async_cancel()
        await self._async_finish_pulse()
        await self._store.async_save(self._data(clean=True))

    async def _async_ha_stop(self, _event: Event) -> None:
        """Do not leave a running motor behind when Home Assistant stops."""
        self._stopping = True
        await self._async_finish_pulse()
        await self._store.async_save(self._data(clean=True))

    @callback
    def async_add_listener(self, listener: CALLBACK_TYPE) -> CALLBACK_TYPE:
        """Call `listener` after every evaluation."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    def _data(self, *, clean: bool) -> dict[str, Any]:
        return {
            "clean": clean and self._stop_failures == 0,
            "enabled": self.enabled,
            "outdoor": self.outdoor,
            "outdoor_day": self.outdoor_day,
            "heating_season": self._heating_season,
            "script": self._script_installed,
            "valve_ran": self._valve_ran.isoformat(),
            "pump_ran": self._pump_ran.isoformat(),
            "control": self.control.as_dict(),
        }

    def _restore(self, data: dict[str, Any]) -> None:
        try:
            outdoor = data["outdoor"]
            # Not stored by version 0.7.0.
            outdoor_day = data.get("outdoor_day", outdoor)
            season = bool(data.get("heating_season", True))
            low, high = PLAUSIBLE_TEMPERATURES
            for value in (outdoor, outdoor_day):
                if value is not None and not low <= value <= high:
                    raise ValueError("Impossible outdoor temperature")
            enabled = bool(data["enabled"])
            now = dt_util.utcnow()
            # A time in the future means that the clock has been set back.
            ran = [
                min(dt_util.as_utc(datetime.fromisoformat(data[key])), now)
                if key in data
                else now
                for key in ("valve_ran", "pump_ran")
            ]
            self.control.restore(data["control"], trust_position=bool(data["clean"]))
        except (AttributeError, KeyError, TypeError, ValueError) as err:
            _LOGGER.warning(
                "Stored data of %s is damaged (%r); starting with the initial settings",
                self.entry.title,
                err,
            )
            return
        self.outdoor, self.outdoor_day = outdoor, outdoor_day
        self._heating_season = season
        self.enabled = enabled
        self._valve_ran, self._pump_ran = ran
        self._script_installed = bool(data.get("script"))

    def _save(self) -> None:
        self._saved = time.monotonic()
        self._store.async_delay_save(lambda: self._data(clean=False), SAVE_DELAY)

    # Commands from entities

    @callback
    def set_enabled(self, enabled: bool) -> None:
        """Turn the heating on or off."""
        self.enabled = enabled
        self._save()
        self.evaluate()

    @callback
    def set_curve(self, key: str, value: float) -> None:
        """Change the curve, also in the settings of the config entry."""
        if key == CONF_INDOOR_TARGET:
            self.curve.indoor_target = value
        elif key == CONF_CURVE_SLOPE:
            self.curve.slope = value
        else:
            self.curve.base = value
        self.hass.config_entries.async_update_entry(
            self.entry, options={**self.entry.options, key: value}
        )
        self.evaluate()

    @callback
    def recalibrate(self) -> None:
        """Close the valve completely to find its position."""
        self.control.recalibrate()
        self.evaluate()

    # State for entities

    @property
    def target(self) -> float:
        """Return the wanted water temperature."""
        outdoor = DEFAULT_OUTDOOR if self.outdoor is None else self.outdoor
        return self.curve.water(outdoor, self.indoor, self.boost)

    @property
    def indoor_correction(self) -> float:
        """Return how much the indoor sensor changes the water temperature."""
        return self.curve.indoor_correction(self.indoor)

    # Control

    @callback
    def _async_tick(self, _now: datetime) -> None:
        if time.monotonic() - self._saved >= SAVE_SECONDS:
            self._save()
        self._check_motor()
        self.evaluate()
        self._inform_script()

    @callback
    def evaluate(self) -> None:
        """Read the sensors, decide what to do and do it."""
        if self._stopping:
            return
        now = time.monotonic()
        self._read_sensors(now)
        flowing = self._update_flow(now)
        self.status, pulse = self._decide(now, flowing)
        pulse = self._exercise(now, pulse)
        self._control_pump(now)
        if pulse and not self._pulse and now - self._pulse_ended >= PULSE_PAUSE:
            self._start_pulse(pulse)
        self._inform_thermostats()
        for listener in list(self._listeners):
            listener()

    def _read_sensors(self, now: float) -> None:
        hours, self._evaluated = (now - self._evaluated) / 3600, now
        state = self.hass.states.get(self._water_sensor)
        water = read_temperature(state, PLAUSIBLE_WATER)
        if state is not None and state.last_reported != self._last_report:
            self._last_report = state.last_reported
            self._travel_since_report = 0.0
            self._silent_at = None
        elif self._travel_since_report >= SILENT_TRAVEL:
            # Moving the valve must change the temperature. Is the sensor frozen?
            if self._silent_at is None:
                self._silent_at = now
            elif now - self._silent_at >= SILENT_RETRY:
                self._silent_at = None
                self._travel_since_report = 0.0
        if water is not None and self._silent_at is None:
            self.water = water
            self._water_known = now
        elif now - self._water_known >= WATER_GRACE:
            self.water = None

        if self._heat_source:
            source = self.hass.states.get(self._heat_source)
            known = source is not None and source.state in (STATE_ON, STATE_OFF)
            self.source.update(now, source.state == STATE_ON if known else None)
        self._update_boost(hours)
        self.indoor = None
        if self._indoor_sensor:
            self.indoor = read_temperature(
                self.hass.states.get(self._indoor_sensor), PLAUSIBLE_TEMPERATURES
            )
        outdoor = read_temperature(
            self.hass.states.get(self._outdoor_sensor), PLAUSIBLE_TEMPERATURES
        )
        if outdoor is None:
            return  # The last known average still applies
        # The house reacts slowly, so moving averages are used.
        self.outdoor = _average(self.outdoor, outdoor, hours, self._outdoor_hours)
        self.outdoor_day = _average(
            self.outdoor_day, outdoor, hours, self._season_hours
        )
        if self.outdoor_day >= self._heating_limit:
            self._heating_season = False
        elif self.outdoor_day <= self._heating_limit - LIMIT_HYSTERESIS:
            self._heating_season = True

    def _linked_thermostats(self) -> list[FloorHeatingController]:
        """Return the selected thermostats of this integration that are loaded."""
        registry = er.async_get(self.hass)
        result = []
        for entity_id in self._thermostats:
            entity = registry.async_get(entity_id)
            entry = entity and self.hass.config_entries.async_get_entry(
                entity.config_entry_id or ""
            )
            if not entry or entry.state is not ConfigEntryState.LOADED:
                continue
            thermostat = getattr(entry, "runtime_data", None)
            if isinstance(thermostat, FloorHeatingController):
                result.append(thermostat)
        return result

    @property
    def _heats(self) -> bool:
        """Return whether the water is heated, or soon will be."""
        return self.status not in (
            ShuntStatus.OFF,
            ShuntStatus.NO_HEATING_NEEDED,
            ShuntStatus.EXERCISE,
        )

    def _update_boost(self, hours: float) -> None:
        """Raise the water temperature for a room that cannot get warm enough.

        A room that needs little heat never lowers it, because the same water also
        supplies other rooms.
        """
        need = max(
            (item.requested_opening or 0.0 for item in self._linked_thermostats()),
            default=0.0,
        )
        if not self._heats:
            need = 0.0  # Warmer water is no help before the heating starts
        wanted = self._max_boost * max(0.0, need - BOOST_START) / (1 - BOOST_START)
        self.boost += (1 - math.exp(-hours / BOOST_HOURS)) * (wanted - self.boost)

    def _inform_thermostats(self) -> None:
        """Tell the thermostats whether the water is heated, and if it circulates.

        Circulation without heat is only possible with a pump that always runs,
        which means one that is not controlled here.
        """
        heated = self._heats and not self.source.shut_off
        self._circulating = (
            not self._heats
            and self._pump is None
            and self.water is not None
            # The short weekly exercise does not end it.
            and (self.control.closed or self._circulating)
        )
        for thermostat in self._linked_thermostats():
            thermostat.set_supply(
                heated=heated, circulating=self._circulating, water=self.water
            )

    def _update_flow(self, now: float) -> bool:
        """Return whether water flows, so that the sensor shows the mixed water."""
        known = [
            state
            for entity_id in ([] if self._open_rooms else self._thermostats)
            if (state := self.hass.states.get(entity_id))
            and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)
        ]
        demand = (
            self.enabled
            and self._heating_season
            and (
                not known
                or any(
                    state.attributes.get("hvac_action")
                    in (HVACAction.HEATING, HVACAction.PREHEATING)
                    for state in known
                )
            )
        )
        if demand:
            self._demand_at = now
        hot = self.water is not None and (
            self.water > self.curve.maximum + PUMP_MARGIN
            # Once stopped, wait for an acceptable temperature.
            or (self._pump_wanted is False and self.status is ShuntStatus.TOO_HOT)
        )
        self._pump_wanted = not hot and now - self._demand_at < PUMP_OVERRUN
        if not known and self._pump is None:
            return demand  # Nothing tells about the flow
        pumping = self._pump is None or self._pump_wanted
        if not (demand and pumping):
            self._flow_since = None
        elif self._flow_since is None:
            self._flow_since = now
            self.control.pause(now + FLOW_DELAY)
        return self._flow_since is not None and now - self._flow_since >= FLOW_DELAY

    def _decide(self, now: float, flowing: bool) -> tuple[ShuntStatus, float]:
        """Return the status and the next motor pulse; the first rule wins."""
        control = self.control
        self._check_overheating(now)
        if self._stop_failures >= STOP_ATTEMPTS:
            return ShuntStatus.MOTOR_FAULT, 0.0
        if not self.enabled:
            return ShuntStatus.OFF, control.close()
        if not self._heating_season:
            return ShuntStatus.NO_HEATING_NEEDED, control.close()
        if self.water is None:
            if now - self._water_known < WATER_GRACE:
                return self.status, 0.0
            return (
                ShuntStatus.SENSOR_FAULT,
                control.close() if self._failsafe_closed else 0.0,
            )
        if self.water > self.curve.maximum + CLOSE_MARGIN or (
            self.status is ShuntStatus.TOO_HOT and self.water > self.curve.maximum
        ):
            return (
                ShuntStatus.TOO_HOT,
                control.close() or control.still_too_hot(now, self.water),
            )
        if not control.calibrated:
            return ShuntStatus.CALIBRATING, control.close()
        if not flowing:
            return ShuntStatus.WAITING_FOR_FLOW, 0.0
        if self._pulse:
            return self.status, 0.0
        pulse = self.source.regulate(now, self.water, self.target, self.curve.maximum)
        if control.starved or self.source.paused:
            return ShuntStatus.WAITING_FOR_HEAT, pulse
        return ShuntStatus.REGULATING, pulse

    def _exercise(self, now: float, pulse: float) -> float:
        """Run a pump and a valve that have stood still for long, one at a time.

        Only when no heat is wanted and the valve is closed; otherwise they move
        anyway. After the opening pulse, the normal control closes the valve again.
        """
        today = dt_util.utcnow()
        # The clock may have been set back.
        self._valve_ran = min(self._valve_ran, today)
        self._pump_ran = min(self._pump_ran, today)
        if (
            self._pump
            and (state := self.hass.states.get(self._pump))
            and state.state == STATE_ON
        ):
            self._pump_ran = today

        resting = self.status in (ShuntStatus.OFF, ShuntStatus.NO_HEATING_NEEDED)
        cool = self.water is None or self.water <= self.curve.maximum
        if (
            not self._exercise_interval
            or not resting
            or not cool
            or not self.control.closed
            or self._pulse
        ):
            self._pump_exercise_until = None
            return pulse
        if self._pump_exercise_until is not None:
            if now >= self._pump_exercise_until:
                self._pump_exercise_until = None
                self._save()
                return pulse
            self._pump_wanted = True
            self.status = ShuntStatus.EXERCISE
            return pulse
        if self._pump and today - self._pump_ran >= self._exercise_interval:
            self._pump_exercise_until = now + EXERCISE_TIME.total_seconds()
            # Also counts when the pump does not answer: try again next time.
            self._pump_ran = today
            self._pump_wanted = True
            self.status = ShuntStatus.EXERCISE
            return pulse
        if today - self._valve_ran >= self._exercise_interval:
            self.status = ShuntStatus.EXERCISE
            return min(EXERCISE_TRAVEL * self._running, MAX_PULSE)
        return pulse

    def _check_overheating(self, now: float) -> None:
        """Tell the user when a closed valve still gives too hot water."""
        if (
            self.water is None
            or self.water <= self.curve.maximum + CLOSE_MARGIN
            or not self.control.closed
        ):
            self._hot_since = None
            if self.water is not None and self.water <= self.curve.maximum:
                self._clear_issue(ISSUE_OVERHEATED)
            return
        if self._hot_since is None:
            self._hot_since = now
        elif now - self._hot_since >= OVERHEAT_SECONDS:
            self._raise_issue(
                ISSUE_OVERHEATED,
                water=f"{self.water:.0f}",
                maximum=f"{self.curve.maximum:.0f}",
            )

    def _control_pump(self, now: float) -> None:
        if self._pump is None or (state := self.hass.states.get(self._pump)) is None:
            return
        wanted = STATE_ON if self._pump_wanted else STATE_OFF
        if state.state in (wanted, STATE_UNAVAILABLE):
            self._pump_commanded = -math.inf
            return
        if now - self._pump_commanded < PUMP_RETRY:
            return
        self._pump_commanded = now
        service = "turn_on" if self._pump_wanted else "turn_off"
        self.entry.async_create_task(
            self.hass, self._async_command_pump(self._pump, service)
        )

    async def _async_command_pump(self, pump: str, service: str) -> None:
        try:
            await self._async_call(pump, service)
        except Exception as err:
            _LOGGER.warning("Could not control the pump %s: %r", pump, err)

    # Failsafe script

    @property
    def script_wanted(self) -> bool:
        """Return whether the failsafe script is used."""
        return self._script_wanted

    @callback
    def _inform_script(self) -> None:
        """Send a sign of life, or remove a script that is no longer wanted."""
        now = time.monotonic()
        if (
            self._beating
            or now - self._beat_at < BEAT_SECONDS
            or not (self._script_wanted or self._script_installed)
        ):
            return
        self._beat_at = now
        self._beating = True
        self.entry.async_create_task(self.hass, self._async_inform_script())

    async def _async_inform_script(self) -> None:
        try:
            if not self._script_wanted:
                if await self.failsafe.async_remove():
                    self._script_installed = False
                    self._save()
                return
            if not self._script_installed:
                # Remembered before the installation, in case it is interrupted.
                self._script_installed = True
                self._save()
            heating = self.enabled and self._heating_season
            await self.failsafe.async_beat(
                self.target, heating, self.curve.water(FAILSAFE_OUTDOOR)
            )
        finally:
            self._beating = False
        if not self.failsafe.failures:
            self._clear_issue(ISSUE_SCRIPT)
        elif self.failsafe.failures >= FAILURES_BEFORE_ISSUE:
            self._raise_issue(ISSUE_SCRIPT)

    # Motor

    async def _async_call(self, entity_id: str, service: str) -> None:
        """Call an action of an actuator and wait for the result."""
        async with asyncio.timeout(CALL_TIMEOUT):
            await self.hass.services.async_call(
                entity_id.partition(".")[0],
                service,
                {ATTR_ENTITY_ID: entity_id},
                blocking=True,
            )

    def _motor_states(self) -> list[str | None]:
        """Return the states of the motor outputs, None for a missing entity."""
        outputs = (
            [self._cover] if self._cover else [self._open_relay, self._close_relay]
        )
        states = [self.hass.states.get(entity_id) for entity_id in outputs]
        return [state.state if state else None for state in states]

    def _check_available(self) -> None:
        """Actions are silently ignored by unavailable entities, so check first."""
        if any(state in (None, STATE_UNAVAILABLE) for state in self._motor_states()):
            raise HomeAssistantError("The motor outputs are not available")

    @callback
    def _check_motor(self) -> None:
        """Stop a motor that runs although it should stand still."""
        now = time.monotonic()
        if (
            self._pulse
            or self._stop_in_progress
            or now - self._pulse_ended < STATE_DELAY
        ):
            return
        running = any(
            state in (STATE_ON, "opening", "closing") for state in self._motor_states()
        )
        if running:
            # Started by someone else, or the last command got lost.
            self._stop_failures += 1
            self._position_lost()
        if running or self._stop_failures:
            self.entry.async_create_task(
                self.hass, self._async_stop_motor(verified=not running)
            )

    def _start_pulse(self, seconds: float) -> None:
        if self._cancel_pulse:
            self._cancel_pulse()
            self._cancel_pulse = None
        self._pulse = seconds
        self.entry.async_create_task(self.hass, self._async_start_pulse(seconds))

    async def _async_start_pulse(self, seconds: float) -> None:
        """Start the motor. Never run it in both directions."""
        opening = seconds > 0
        try:
            self._check_available()
            if self._cover:
                await self._async_call(
                    self._cover, "open_cover" if opening else "close_cover"
                )
            else:
                start, other = self._open_relay, self._close_relay
                if not opening:
                    start, other = other, start
                await self._async_call(other, "turn_off")
                state = self.hass.states.get(other)
                if state is None or state.state != STATE_OFF:
                    raise HomeAssistantError(f"{other} is not off")
                if self._stopping:
                    self._pulse = 0.0
                    return
                await self._async_call(start, "turn_on")
        except Exception as err:
            _LOGGER.debug("%s: the motor did not start: %r", self.entry.title, err)
            self._pulse = 0.0
            self._position_lost()
            await self._async_stop_motor()
            return
        self._started = time.monotonic()
        if self._stopping:
            await self._async_finish_pulse()
            return
        self._cancel_pulse = async_call_later(
            self.hass, abs(seconds), self._async_pulse_done
        )

    async def _async_pulse_done(self, _now: datetime) -> None:
        self._cancel_pulse = None
        await self._async_finish_pulse()
        if not self._stopping:
            self._cancel_pulse = async_call_later(
                self.hass, PULSE_PAUSE, self._async_pause_done
            )

    @callback
    def _async_pause_done(self, _now: datetime) -> None:
        self._cancel_pulse = None
        self.evaluate()

    async def _async_finish_pulse(self) -> None:
        """Stop the motor and register how far it has moved."""
        if self._cancel_pulse:
            self._cancel_pulse()
            self._cancel_pulse = None
        await self._async_stop_motor()
        pulse, started = self._pulse, self._started
        self._pulse, self._started = 0.0, None
        if started is None:
            return
        now = self._pulse_ended = time.monotonic()
        seconds = math.copysign(now - started, pulse)
        self._valve_ran = dt_util.utcnow()
        before = self.control.position
        self.control.moved(seconds, now, self.water)
        if self.status in (ShuntStatus.REGULATING, ShuntStatus.WAITING_FOR_HEAT):
            self._travel_since_report += abs(self.control.position - before)
        if not self._stopping:
            self._save()

    async def _async_stop_motor(self, *, verified: bool = True) -> None:
        """Turn off the motor; the next check tries again if it fails.

        With `verified` False, the motor was seen running after an earlier stop, and
        a successful command is not enough to believe that it stands still.
        """
        self._stop_in_progress = True
        try:
            failed = not await self._async_send_stop()
        finally:
            self._stop_in_progress = False
        if not failed:
            if verified:
                self._stop_failures = 0
                self._clear_issue(ISSUE_MOTOR)
        else:
            self._stop_failures += 1
            self._position_lost()
        if self._stop_failures >= STOP_ATTEMPTS:
            if ISSUE_MOTOR not in self._issues:
                _LOGGER.warning("%s: the motor cannot be stopped", self.entry.title)
            self._raise_issue(ISSUE_MOTOR)

    async def _async_send_stop(self) -> bool:
        """Turn off all outputs of the motor; return whether it worked."""
        calls = (
            [(self._cover, "stop_cover")]
            if self._cover
            else [(self._open_relay, "turn_off"), (self._close_relay, "turn_off")]
        )
        done = True
        try:
            self._check_available()
        except HomeAssistantError:
            done = False
        for entity_id, service in calls:
            try:
                await self._async_call(entity_id, service)
            except Exception as err:
                done = False
                _LOGGER.debug("Could not stop %s: %r", entity_id, err)
        return done

    def _position_lost(self) -> None:
        self.control.recalibrate()

    # Repair issues

    def _raise_issue(self, key: str, **placeholders: str) -> None:
        if key in self._issues:
            return
        self._issues.add(key)
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            f"{key}_{self.entry.entry_id}",
            is_fixable=False,
            severity=ir.IssueSeverity.ERROR,
            translation_key=key,
            translation_placeholders={"name": self.entry.title, **placeholders},
        )

    def _clear_issue(self, key: str) -> None:
        if key in self._issues:
            self._issues.discard(key)
            ir.async_delete_issue(self.hass, DOMAIN, f"{key}_{self.entry.entry_id}")
