"""Control logic of one floor heating zone."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from enum import StrEnum
import logging
from typing import Any

from homeassistant.components.climate import HVACMode
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import (
    ATTR_ENTITY_ID,
    EVENT_HOMEASSISTANT_STOP,
    STATE_ON,
    STATE_UNAVAILABLE,
    STATE_UNKNOWN,
)
from homeassistant.core import (
    CALLBACK_TYPE,
    Event,
    EventStateChangedData,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.event import (
    async_track_point_in_utc_time,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import (
    CONF_CLOSING_SECONDS,
    CONF_COMFORT_INTERVAL_MINUTES,
    CONF_COMFORT_MAX_EXCESS,
    CONF_COMFORT_OPEN_MINUTES,
    CONF_EXERCISE_DAYS,
    CONF_FAILSAFE_MODE,
    CONF_HEATING_WARNING_HOURS,
    CONF_INITIAL_HYSTERESIS,
    CONF_INITIAL_TARGET,
    CONF_INVERT,
    CONF_MANUAL_MINUTES,
    CONF_MAX_TEMP,
    CONF_MIN_CYCLE_MINUTES,
    CONF_MIN_TEMP,
    CONF_OPENING_SECONDS,
    CONF_SENSOR_TIMEOUT_HOURS,
    CONF_SURPLUS,
    CONF_TEMPERATURE_SENSOR,
    CONF_VALVES,
    DEFAULTS,
    DOMAIN,
    EXERCISE_TIME,
    FAILSAFE_OPEN,
    HEATING_PROGRESS,
    ISSUE_INSUFFICIENT_HEAT,
    MAX_RETRY_TICKS,
    PLAUSIBLE_TEMPERATURES,
    RETRIES_BEFORE_WARNING,
    SAVE_INTERVAL,
    SENSOR_BURST,
    SENSOR_GRACE,
    SENSOR_INTERVAL,
    SUPPLY_VALID,
    SURPLUS_START,
    SURPLUS_STOP,
    SURPLUS_WATER_START,
    SURPLUS_WATER_STOP,
    TICK,
)
from .predictor import PredictiveControl
from .readings import read_temperature
from .valve import ValveState, ValveTravel

_LOGGER = logging.getLogger(__name__)

STORAGE_VERSION = 1
SAVE_DELAY = 10

type FloorHeatingConfigEntry = ConfigEntry[FloorHeatingController]


class Reason(StrEnum):
    """Why the valve is where it is."""

    OFF = "off"
    EXERCISE = "exercise"
    MANUAL_OPEN = "manual_open"
    MANUAL_CLOSE = "manual_close"
    WAITING_FOR_SENSOR = "waiting_for_sensor"
    SENSOR_FAULT = "sensor_fault"
    HEAT_DEMAND = "heat_demand"
    COMFORT_CYCLE = "comfort_cycle"
    SURPLUS_HEAT = "surplus_heat"
    SATISFIED = "satisfied"


@dataclass
class Supply:
    """What the shunt of this zone has told about its water."""

    received: datetime
    heated: bool
    # Water that circulates without being heated, and its temperature
    circulating: bool
    water: float | None


@dataclass
class Override:
    """A manual valve command; `until` is None when it lasts until resumed."""

    is_open: bool
    until: datetime | None


def get_store(hass: HomeAssistant, entry_id: str) -> Store[dict[str, Any]]:
    """Return the storage of a config entry."""
    return Store(hass, STORAGE_VERSION, f"{DOMAIN}.{entry_id}")


async def async_command_valve(
    hass: HomeAssistant, entity_id: str, is_open: bool, invert: bool
) -> None:
    """Open or close one actuator."""
    domain = entity_id.partition(".")[0]
    energise = is_open != invert
    if domain == "valve":
        service = "open_valve" if energise else "close_valve"
    else:
        service = "turn_on" if energise else "turn_off"
    try:
        await hass.services.async_call(domain, service, {ATTR_ENTITY_ID: entity_id})
    except HomeAssistantError as err:
        _LOGGER.debug(
            "Could not call %s.%s for %s: %s", domain, service, entity_id, err
        )


def _parse_time(value: str) -> datetime:
    """Parse a stored time."""
    parsed = dt_util.parse_datetime(value, raise_on_error=True)
    return dt_util.as_utc(parsed)


class FloorHeatingController:
    """Decide when the valve is open and keep the actuators in sync."""

    model = "Adaptive floor heating thermostat"

    def __init__(self, hass: HomeAssistant, entry: FloorHeatingConfigEntry) -> None:
        """Initialise from the config entry options."""
        self.hass = hass
        self.entry = entry
        options = {**DEFAULTS, **entry.options}
        self._sensor: str = options[CONF_TEMPERATURE_SENSOR]
        self._valves: list[str] = options[CONF_VALVES]
        self._invert: bool = options[CONF_INVERT]
        self.min_temp: float = options[CONF_MIN_TEMP]
        self.max_temp: float = options[CONF_MAX_TEMP]
        self._opening = timedelta(seconds=options[CONF_OPENING_SECONDS])
        self._closing = timedelta(seconds=options[CONF_CLOSING_SECONDS])
        min_cycle = timedelta(minutes=options[CONF_MIN_CYCLE_MINUTES])
        self._min_open = self._opening + min_cycle
        self._min_closed = self._closing + min_cycle
        self._comfort_interval = timedelta(
            minutes=options[CONF_COMFORT_INTERVAL_MINUTES]
        )
        self._comfort_open = timedelta(minutes=options[CONF_COMFORT_OPEN_MINUTES])
        self._comfort_max_excess: float = options[CONF_COMFORT_MAX_EXCESS]
        self._failsafe_open = options[CONF_FAILSAFE_MODE] == FAILSAFE_OPEN
        self._sensor_timeout = timedelta(hours=options[CONF_SENSOR_TIMEOUT_HOURS])
        self._heating_warning = timedelta(hours=options[CONF_HEATING_WARNING_HOURS])
        self._exercise_interval = timedelta(days=options[CONF_EXERCISE_DAYS])
        self.manual_duration = timedelta(minutes=options[CONF_MANUAL_MINUTES])

        self.hvac_mode = HVACMode.HEAT
        self.target: float = options[CONF_INITIAL_TARGET]
        self.temperature: float | None = None
        self.comfort_enabled = True
        self.comfort_until: datetime | None = None
        self.override: Override | None = None
        self.reason = Reason.WAITING_FOR_SENSOR
        self.valve_open = False
        self.control = PredictiveControl(
            hysteresis=options[CONF_INITIAL_HYSTERESIS],
            min_phase_seconds=(self._min_open + self._min_closed).total_seconds() / 2,
        )

        now = dt_util.utcnow()
        self._demand = False
        self._gives_surplus: bool = options[CONF_SURPLUS]
        self._surplus = False
        self._supply: Supply | None = None
        # Since when an open valve gives heat.
        self._heated_since = now - timedelta(days=365)
        self._evaluated = now
        self._actuators_ok = True
        self._valve_changed = now
        # Heat demand may not move the valve before this time.
        self._hold_until = now
        self._sensor_lost: datetime | None = now
        # When the sensor last reported, once it has been silent for too long.
        self._silent_since: datetime | None = None
        self._sensor_budget = float(SENSOR_BURST)
        self._sensor_evaluated = now
        # Start and temperature of heating that has not made progress since.
        self._heating_since: tuple[datetime, float] | None = None
        self._issue = False
        self._exercise_until: datetime | None = None
        self._exercise_open = False
        # Per actuator that does not follow: failed commands, ticks to wait.
        self._retries: dict[str, tuple[int, int]] = {}
        self._travel = self._new_travel()
        self._saved = now
        self._store = get_store(hass, entry.entry_id)
        self._listeners: list[CALLBACK_TYPE] = []
        self._unsubscribe: list[CALLBACK_TYPE] = []
        self._cancel_deadline: CALLBACK_TYPE | None = None

    # Life cycle

    async def async_start(self) -> None:
        """Restore state and start controlling."""
        data = await self._store.async_load()
        if data is None or not self._restore(data):
            # Unknown history: adopt the current position of the actuators.
            self.valve_open = any(
                self._actual_open(entity_id) for entity_id in self._valves
            )
            if self.valve_open:
                self.control.assume_heated()
        self._travel = self._new_travel()
        self._read_sensor(self.hass.states.get(self._sensor))
        self._unsubscribe = [
            async_track_state_change_event(
                self.hass, [self._sensor], self._async_sensor_changed
            ),
            async_track_time_interval(self.hass, self._async_tick, TICK),
            self.hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, self._async_ha_stop),
        ]
        self._evaluate(sync=True)

    @callback
    def async_cancel(self) -> None:
        """Stop all timers and listeners."""
        self._delete_issue()
        for unsubscribe in self._unsubscribe:
            unsubscribe()
        self._unsubscribe = []
        if self._cancel_deadline:
            self._cancel_deadline()
            self._cancel_deadline = None

    async def async_stop(self) -> None:
        """Stop controlling. The actuators are left as they are."""
        self.async_cancel()
        await self._store.async_save(self._data())

    @callback
    def async_add_listener(self, listener: CALLBACK_TYPE) -> CALLBACK_TYPE:
        """Call `listener` after every evaluation."""
        self._listeners.append(listener)
        return lambda: self._listeners.remove(listener)

    @property
    def _min_phase(self) -> timedelta:
        """Return how long the valve must at least stay where it is."""
        return self._min_open if self.valve_open else self._min_closed

    def _new_travel(self) -> ValveTravel:
        return ValveTravel(
            self._opening.total_seconds(),
            self._closing.total_seconds(),
            is_open=self.valve_open,
        )

    @callback
    def _save(self) -> None:
        """Save soon. Several changes are saved together."""
        self._saved = dt_util.utcnow()
        self._store.async_delay_save(self._data, SAVE_DELAY)

    @callback
    def _async_ha_stop(self, _event: Event) -> None:
        """Save what was learned; Home Assistant writes it before it exits."""
        self._save()

    @callback
    def _data(self) -> dict[str, Any]:
        override = self.override
        return {
            "saved": self._evaluated.isoformat(),
            "hvac_mode": self.hvac_mode,
            "target": self.target,
            "comfort_enabled": self.comfort_enabled,
            "learning_enabled": self.control.enabled,
            "demand": self._demand,
            "valve_open": self.valve_open,
            "valve_changed": self._valve_changed.isoformat(),
            "override": override
            and {
                "is_open": override.is_open,
                "until": override.until and override.until.isoformat(),
            },
            "heating_since": self._heating_since
            and [self._heating_since[0].isoformat(), self._heating_since[1]],
            "control": self.control.as_dict(),
        }

    def _restore(self, data: dict[str, Any]) -> bool:
        """Restore stored data; return False and change nothing if it is damaged."""
        try:
            hvac_mode = HVACMode(data["hvac_mode"])
            if hvac_mode not in (HVACMode.HEAT, HVACMode.OFF):
                raise ValueError("Unknown mode")
            target = min(max(float(data["target"]), self.min_temp), self.max_temp)
            valve_changed = _parse_time(data["valve_changed"])
            saved = _parse_time(data.get("saved", data["valve_changed"]))
            override = None
            if stored := data["override"]:
                until = stored["until"]
                override = Override(
                    bool(stored["is_open"]), _parse_time(until) if until else None
                )
            heating_since = None
            if stored := data.get("heating_since"):
                heating_since = (_parse_time(stored[0]), float(stored[1]))
            comfort_enabled = bool(data["comfort_enabled"])
            learning_enabled = bool(data["learning_enabled"])
            demand, valve_open = bool(data["demand"]), bool(data["valve_open"])
        except (AttributeError, LookupError, TypeError, ValueError) as err:
            _LOGGER.warning(
                "Stored data of %s is damaged (%r); starting with the initial settings",
                self.entry.title,
                err,
            )
            return False

        self.hvac_mode, self.target, self.override = hvac_mode, target, override
        self.comfort_enabled = comfort_enabled
        self._heating_since = heating_since
        self._demand, self.valve_open = demand, valve_open
        self._valve_changed = valve_changed
        self._hold_until = valve_changed + self._min_phase
        # Not stored by version 0.1, which had another model.
        if control := data.get("control"):
            try:
                self.control.restore(control)
            except (AttributeError, KeyError, TypeError, ValueError) as err:
                _LOGGER.warning(
                    "The learned data of %s is damaged (%r); learning starts again",
                    self.entry.title,
                    err,
                )
        self.control.enabled = learning_enabled
        now = self._evaluated
        self._evaluated = saved
        self._follow_clock(now)
        self._evaluated = now
        return True

    def _follow_clock(self, now: datetime) -> None:
        """Move all stored times if the clock was set back since last time.

        Otherwise the valve would be locked until the clock has caught up. This
        happens to computers without a battery-backed clock.
        """
        if now >= self._evaluated:
            return
        correction = now - self._evaluated
        self._evaluated = now
        self._valve_changed += correction
        self._hold_until += correction
        self._sensor_evaluated += correction
        self._saved += correction
        self._travel.shift(correction.total_seconds())
        if self.comfort_until:
            self.comfort_until += correction
        if self._exercise_until:
            self._exercise_until += correction
        if self._supply:
            self._supply.received += correction
        self._heated_since += correction
        if self._heating_since:
            since, temp = self._heating_since
            self._heating_since = (since + correction, temp)
        if self._sensor_lost:
            self._sensor_lost += correction
        if self.override and self.override.until:
            self.override.until += correction

    # Commands from entities

    @callback
    def set_target(self, target: float) -> None:
        """Set the target temperature."""
        self.target = target
        self._changed()

    @callback
    def set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set the mode. Switching off also ends a manual command."""
        self.hvac_mode = hvac_mode
        if hvac_mode == HVACMode.OFF:
            self.override = None
        self._changed()

    @callback
    def set_override(self, is_open: bool, duration: timedelta | None) -> None:
        """Hold the valve fully open or closed for a time, or until resumed.

        The time counts from when the valve has had time to reach the position.
        """
        until = None
        if duration is not None:
            until = dt_util.utcnow() + duration
            until += self._opening if is_open else self._closing
        self.override = Override(is_open, until)
        self._changed()

    @callback
    def resume_automatic(self) -> None:
        """End a manual command."""
        self.override = None
        self._changed()

    @callback
    def set_comfort_enabled(self, enabled: bool) -> None:
        """Enable or disable the floor comfort cycle."""
        self.comfort_enabled = enabled
        self._changed()

    @callback
    def set_learning_enabled(self, enabled: bool) -> None:
        """Use predictive control, or the initial hysteresis only."""
        self.control.enabled = enabled
        self._changed()

    @callback
    def set_supply(
        self, *, heated: bool, circulating: bool, water: float | None
    ) -> None:
        """Receive what the shunt knows about the water; it repeats this often."""
        now = dt_util.utcnow()
        before = self._supply
        if heated and before and not before.heated:
            self._heated_since = now
        self._supply = Supply(now, heated, circulating, water)
        if (
            before is None
            or before.heated != heated
            or before.circulating != circulating
        ):
            self._evaluate()

    @callback
    def reset_learning(self) -> None:
        """Forget everything that has been learned."""
        self.control.reset()
        self._changed()

    @callback
    def _changed(self) -> None:
        self._evaluate(force=True)
        self._save()

    # State for entities

    @property
    def valve_state(self) -> ValveState:
        """Return the estimated valve state."""
        return self._travel.state(dt_util.utcnow().timestamp())

    @property
    def valve_position(self) -> int:
        """Return the estimated valve position in percent."""
        return round(100 * self._travel.position(dt_util.utcnow().timestamp()))

    @property
    def predicted_temperature(self) -> float | None:
        """Return where the room settles with the heat that is in the floor."""
        if self.temperature is None:
            return None
        return self.control.settles_at(self.temperature)

    @property
    def requested_opening(self) -> float | None:
        """Return the average valve opening that the control aims at, 0 to 1."""
        if (
            self.hvac_mode == HVACMode.OFF
            or self.temperature is None
            or not self.control.predictive
        ):
            return None
        return self.control.duty(self.target, self.temperature)

    # Inputs

    @callback
    def _async_sensor_changed(self, event: Event[EventStateChangedData]) -> None:
        """Handle a new temperature, but do not let a noisy sensor use up the CPU."""
        self._read_sensor(event.data["new_state"])
        now = dt_util.utcnow()
        earned = (now - self._sensor_evaluated) / SENSOR_INTERVAL
        self._sensor_evaluated = now
        self._sensor_budget = min(self._sensor_budget + earned, SENSOR_BURST)
        if self._sensor_budget >= 1:
            self._sensor_budget -= 1
            self._evaluate()

    @callback
    def _async_tick(self, _now: datetime) -> None:
        self._read_sensor(self.hass.states.get(self._sensor))
        self._evaluate(sync=True)
        if dt_util.utcnow() - self._saved >= SAVE_INTERVAL:
            self._save()

    @callback
    def _async_deadline(self, _now: datetime) -> None:
        self._cancel_deadline = None
        self._evaluate()

    def _read_sensor(self, state: State | None) -> None:
        """Store a valid reading; keep the last one while the sensor is missing."""
        value = read_temperature(state, PLAUSIBLE_TEMPERATURES)
        if state is None or value is None or self._is_silent(state):
            if self._sensor_lost is None:
                self._sensor_lost = dt_util.utcnow()
            return
        self.temperature = value
        self._sensor_lost = None

    def _is_silent(self, state: State) -> bool:
        """Return whether the sensor has stopped reporting although it is heated.

        A sensor may be silent for long in a steady room. But if the valve has been
        open for hours without any report, the shown temperature cannot be trusted.
        """
        if self._silent_since == state.last_reported:
            return True
        now = dt_util.utcnow()
        if (
            self._sensor_timeout
            and self.valve_open
            and self._heated(now)
            and now - self._valve_changed >= self._sensor_timeout
            and now - self._heated_since >= self._sensor_timeout
            and now - state.last_reported >= self._sensor_timeout
        ):
            _LOGGER.warning(
                "%s has not reported since %s although the floor is heated; "
                "it is treated as unavailable",
                self._sensor,
                state.last_reported,
            )
            self._silent_since = state.last_reported
            return True
        self._silent_since = None
        return False

    # Control

    @callback
    def _evaluate(self, *, force: bool = False, sync: bool = False) -> None:
        """Decide the valve position and act on it.

        `force` skips the minimum cycle time after a user action. `sync` re-sends
        the command to actuators that are not in the commanded position.
        """
        now = dt_util.utcnow()
        self._follow_clock(now)
        sensor_fault = (
            self._sensor_lost is not None and now - self._sensor_lost >= SENSOR_GRACE
        )
        if sensor_fault:
            self.temperature = None
        self._follow_room(now)
        if self.override and self.override.until and now >= self.override.until:
            self.override = None

        self._update_demand(now, force)
        self._update_comfort(now)
        self._update_surplus(now)
        self._update_exercise(now)
        is_open, self.reason = self._decide(sensor_fault)

        if changed := is_open != self.valve_open:
            self._move_valve(is_open, now)
        if changed or sync:
            self._sync_actuators(changed)
        self._check_heating(now)
        self._schedule_deadline(now)
        for listener in list(self._listeners):
            listener()

    def _heated(self, now: datetime) -> bool:
        """Return whether an open valve heats the floor, as far as is known."""
        supply = self._supply
        return supply is None or supply.heated or now - supply.received > SUPPLY_VALID

    def _update_surplus(self, now: datetime) -> None:
        """Decide whether the room gives away heat to rooms on the same water."""
        supply = self._supply
        self._surplus = (
            self._gives_surplus
            and self.hvac_mode == HVACMode.HEAT
            and not self._demand
            and self.temperature is not None
            and supply is not None
            and not self._heated(now)
            and supply.circulating
            and supply.water is not None
            and supply.water - self.temperature
            <= (SURPLUS_WATER_STOP if self._surplus else SURPLUS_WATER_START)
            and self.temperature - self.target
            >= (SURPLUS_STOP if self._surplus else SURPLUS_START)
        )

    def _follow_room(self, now: datetime) -> None:
        """Update the model with what happened since the last evaluation."""
        middle = (self._evaluated.timestamp() + now.timestamp()) / 2
        self._evaluated = now
        heated = self._heated(now)
        self.control.advance(
            now.timestamp(),
            # Water that is not heated does not warm the floor.
            self._travel.position(middle) if heated else 0.0,
            self.temperature if self._sensor_lost is None else None,
            target=self.target,
            learn=heated and self.hvac_mode != HVACMode.OFF and self._actuators_ok,
        )

    def _update_demand(self, now: datetime, force: bool) -> None:
        """Update the heat demand and respect the minimum cycle time."""
        if self.hvac_mode == HVACMode.OFF:
            self._demand = False
            return
        if self.temperature is None:
            return
        wanted = self.control.wants_heat(self.target, self.temperature, self._demand)
        if wanted == self._demand:
            return
        if not force and wanted != self.valve_open and now < self._hold_until:
            return
        self._demand = wanted

    def _check_heating(self, now: datetime) -> None:
        """Tell the user when full heating does not make the room warmer."""
        if (
            not self._heating_warning
            or not self._demand
            or not self._heated(now)
            or self.override
            or (
                self.temperature is not None
                and self.temperature >= self.target - HEATING_PROGRESS
            )
        ):
            self._heating_since = None
            self._delete_issue()
            return
        if self.temperature is None:
            return
        if (
            self._heating_since is None
            or self.temperature >= self._heating_since[1] + HEATING_PROGRESS
        ):
            self._heating_since = (now, self.temperature)
            self._delete_issue()
        elif not self._issue and now - self._heating_since[0] >= self._heating_warning:
            self._issue = True
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                self._issue_id,
                is_fixable=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=ISSUE_INSUFFICIENT_HEAT,
                translation_placeholders={
                    "name": self.entry.title,
                    "hours": f"{self._heating_warning / timedelta(hours=1):g}",
                    "temperature": f"{self.temperature:.1f}",
                    "target": f"{self.target:.1f}",
                },
            )

    @property
    def _issue_id(self) -> str:
        return f"{ISSUE_INSUFFICIENT_HEAT}_{self.entry.entry_id}"

    def _delete_issue(self) -> None:
        if self._issue:
            self._issue = False
            ir.async_delete_issue(self.hass, DOMAIN, self._issue_id)

    def _update_comfort(self, now: datetime) -> None:
        """Start or end the cycle that keeps the floor from getting cold."""
        allowed = (
            self.comfort_enabled
            and self.hvac_mode == HVACMode.HEAT
            and self.override is None
            and not self._demand
            and self.temperature is not None
            and self.temperature <= self.target + self._comfort_max_excess
        )
        if self.comfort_until is not None:
            if not allowed or now >= self.comfort_until:
                self.comfort_until = None
        elif (
            allowed
            and not self.valve_open
            and now - self._valve_changed >= self._comfort_interval
        ):
            self.comfort_until = now + self._opening + self._comfort_open

    def _update_exercise(self, now: datetime) -> None:
        """Move a valve that has stood still for long, so that it does not seize."""
        if self._exercise_until is not None:
            if self.override or now >= self._exercise_until:
                self._exercise_until = None
        elif (
            self._exercise_interval
            and not self.override
            and now - self._valve_changed >= self._exercise_interval
        ):
            self._exercise_open = not self.valve_open
            travel = self._opening if self._exercise_open else self._closing
            self._exercise_until = now + travel + EXERCISE_TIME

    def _decide(self, sensor_fault: bool) -> tuple[bool, Reason]:
        """Return the wanted valve position; the first matching rule wins."""
        if self.override:
            if self.override.is_open:
                return True, Reason.MANUAL_OPEN
            return False, Reason.MANUAL_CLOSE
        if self._exercise_until:
            return self._exercise_open, Reason.EXERCISE
        if self.hvac_mode == HVACMode.OFF:
            return False, Reason.OFF
        if sensor_fault:
            return self._failsafe_open, Reason.SENSOR_FAULT
        if self.temperature is None:
            return self.valve_open, Reason.WAITING_FOR_SENSOR
        if self._demand:
            return True, Reason.HEAT_DEMAND
        if self._surplus:
            return True, Reason.SURPLUS_HEAT
        if self.comfort_until:
            return True, Reason.COMFORT_CYCLE
        return False, Reason.SATISFIED

    def _move_valve(self, is_open: bool, now: datetime) -> None:
        """Register a new valve command."""
        _LOGGER.debug("%s valve: %s", "Opening" if is_open else "Closing", self.reason)
        self.valve_open = is_open
        self._valve_changed = now
        self._hold_until = now + self._min_phase
        self._travel.command(is_open, now.timestamp())
        self._save()

    def _actual_open(self, entity_id: str) -> bool | None:
        """Return the reported actuator position, None if not known."""
        state = self.hass.states.get(entity_id)
        if state is None or state.state in (STATE_UNAVAILABLE, STATE_UNKNOWN):
            return None
        return (state.state in (STATE_ON, "open", "opening")) != self._invert

    def _sync_actuators(self, changed: bool) -> None:
        """Command every available actuator that is not where it should be."""
        self._actuators_ok = True
        if changed:
            # Always try a new position at once, but keep count of the failures.
            self._retries = {key: (n, 0) for key, (n, _) in self._retries.items()}
        for entity_id in self._valves:
            if self._actual_open(entity_id) == self.valve_open:
                self._retries.pop(entity_id, None)
                continue
            state = self.hass.states.get(entity_id)
            if not changed and (state is None or state.state != STATE_UNKNOWN):
                # Moved by someone else, or did not react: do not learn from it.
                self._actuators_ok = False
            if state is None or state.state == STATE_UNAVAILABLE:
                # Command it at once when it is back.
                self._retries.pop(entity_id, None)
            elif self._may_retry(entity_id):
                self.entry.async_create_task(
                    self.hass,
                    async_command_valve(
                        self.hass, entity_id, self.valve_open, self._invert
                    ),
                )

    def _may_retry(self, entity_id: str) -> bool:
        """Limit how often an actuator that does not follow is commanded."""
        failures, wait = self._retries.get(entity_id, (0, 0))
        if wait > 0:
            self._retries[entity_id] = (failures, wait - 1)
            return False
        if failures == RETRIES_BEFORE_WARNING:
            _LOGGER.warning(
                "%s does not follow the thermostat %s: it should be %s",
                entity_id,
                self.entry.title,
                "open" if self.valve_open else "closed",
            )
        self._retries[entity_id] = (
            failures + 1,
            min(2 ** min(failures, 10) - 1, MAX_RETRY_TICKS),
        )
        return True

    def _schedule_deadline(self, now: datetime) -> None:
        """Wake up exactly when the next timed event is due."""
        if self._cancel_deadline:
            self._cancel_deadline()
            self._cancel_deadline = None
        deadlines = [
            dt_util.utc_from_timestamp(self._travel.done_at),
            self.comfort_until,
            self._exercise_until,
            self.override.until if self.override else None,
        ]
        if upcoming := [when for when in deadlines if when and when > now]:
            self._cancel_deadline = async_track_point_in_utc_time(
                self.hass, self._async_deadline, min(upcoming)
            )
