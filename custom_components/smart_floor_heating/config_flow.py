"""Config and options flow of the Smart Floor Heating Thermostat integration."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.const import CONF_NAME, UnitOfTemperature
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er, selector
from homeassistant.helpers.schema_config_entry_flow import (
    SchemaCommonFlowHandler,
    SchemaConfigFlowHandler,
    SchemaFlowError,
    SchemaFlowFormStep,
    SchemaFlowMenuStep,
)

from .compat import vol
from .const import (
    CONF_CLOSE_RELAY,
    CONF_CLOSING_SECONDS,
    CONF_COMFORT_INTERVAL_MINUTES,
    CONF_COMFORT_MAX_EXCESS,
    CONF_COMFORT_OPEN_MINUTES,
    CONF_CURVE_BASE,
    CONF_CURVE_SLOPE,
    CONF_DEADBAND,
    CONF_EXERCISE_DAYS,
    CONF_FAILSAFE_MODE,
    CONF_HEAT_SOURCE,
    CONF_HEATING_LIMIT,
    CONF_HEATING_WARNING_HOURS,
    CONF_INDOOR_INFLUENCE,
    CONF_INDOOR_SENSOR,
    CONF_INDOOR_TARGET,
    CONF_INITIAL_HYSTERESIS,
    CONF_INITIAL_TARGET,
    CONF_INVERT,
    CONF_MANUAL_MINUTES,
    CONF_MAX_BOOST,
    CONF_MAX_TEMP,
    CONF_MAX_WATER,
    CONF_MIN_CYCLE_MINUTES,
    CONF_MIN_TEMP,
    CONF_MIN_WATER,
    CONF_MOTOR_COVER,
    CONF_OPEN_RELAY,
    CONF_OPEN_ROOMS,
    CONF_OPENING_SECONDS,
    CONF_OUTDOOR_HOURS,
    CONF_OUTDOOR_SENSOR,
    CONF_PUMP,
    CONF_RUNNING_SECONDS,
    CONF_SENSOR_TIMEOUT_HOURS,
    CONF_SETTLE_SECONDS,
    CONF_SHELLY_SCRIPT,
    CONF_SOURCE_WAIT_MINUTES,
    CONF_SURPLUS,
    CONF_TEMPERATURE_SENSOR,
    CONF_THERMOSTATS,
    CONF_TYPE,
    CONF_VALVES,
    CONF_WATER_FAILSAFE,
    CONF_WATER_SENSOR,
    DEFAULTS,
    DOMAIN,
    FAILSAFE_CLOSED,
    FAILSAFE_HOLD,
    FAILSAFE_OPEN,
    SHUNT_DEFAULTS,
    TYPE_SHUNT,
    TYPE_THERMOSTAT,
)
from .shelly_failsafe import script_settings


def _number(
    minimum: float, maximum: float, step: float, unit: str
) -> selector.NumberSelector:
    return selector.NumberSelector(
        selector.NumberSelectorConfig(
            min=minimum,
            max=maximum,
            step=step,
            unit_of_measurement=unit,
            mode=selector.NumberSelectorMode.BOX,
        )
    )


def _schema(
    fields: dict[str, selector.Selector], defaults: dict[str, Any] = DEFAULTS
) -> dict[Any, Any]:
    return {
        vol.Required(key, default=defaults[key])
        if key in defaults
        else vol.Required(key): field
        for key, field in fields.items()
    }


CELSIUS = UnitOfTemperature.CELSIUS

ENTITIES_SCHEMA = _schema(
    {
        CONF_TEMPERATURE_SENSOR: selector.EntitySelector(
            selector.EntitySelectorConfig(
                domain="sensor", device_class=SensorDeviceClass.TEMPERATURE
            )
        ),
        CONF_VALVES: selector.EntitySelector(
            selector.EntitySelectorConfig(
                domain=["switch", "valve", "input_boolean"], multiple=True
            )
        ),
        CONF_INVERT: selector.BooleanSelector(),
    }
)
CONTROL_SCHEMA = _schema(
    {
        CONF_INITIAL_TARGET: _number(5, 35, 0.1, CELSIUS),
        CONF_MIN_TEMP: _number(5, 35, 0.5, CELSIUS),
        CONF_MAX_TEMP: _number(5, 35, 0.5, CELSIUS),
        CONF_OPENING_SECONDS: _number(0, 1800, 1, "s"),
        CONF_CLOSING_SECONDS: _number(0, 1800, 1, "s"),
        CONF_MIN_CYCLE_MINUTES: _number(0, 240, 1, "min"),
        CONF_INITIAL_HYSTERESIS: _number(0.05, 3, 0.05, CELSIUS),
        CONF_FAILSAFE_MODE: selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[FAILSAFE_CLOSED, FAILSAFE_OPEN],
                translation_key=CONF_FAILSAFE_MODE,
            )
        ),
        CONF_SENSOR_TIMEOUT_HOURS: _number(0, 168, 1, "h"),
        CONF_HEATING_WARNING_HOURS: _number(0, 720, 1, "h"),
        CONF_EXERCISE_DAYS: _number(0, 60, 1, "d"),
    }
)
COMFORT_SCHEMA = _schema(
    {
        CONF_COMFORT_INTERVAL_MINUTES: _number(10, 2880, 1, "min"),
        CONF_COMFORT_OPEN_MINUTES: _number(1, 480, 1, "min"),
        CONF_COMFORT_MAX_EXCESS: _number(0, 5, 0.1, CELSIUS),
        CONF_MANUAL_MINUTES: _number(1, 1440, 1, "min"),
        CONF_SURPLUS: selector.BooleanSelector(),
    }
)


def _entities(
    domain: str | list[str], device_class: str | None = None, **config: Any
) -> selector.EntitySelector:
    if device_class:
        config["device_class"] = device_class
    return selector.EntitySelector(
        selector.EntitySelectorConfig(domain=domain, **config)
    )


_RELAYS = ["switch", "input_boolean"]
SHUNT_SCHEMA = {
    **_schema(
        {
            CONF_WATER_SENSOR: _entities("sensor", SensorDeviceClass.TEMPERATURE),
            CONF_OUTDOOR_SENSOR: _entities("sensor", SensorDeviceClass.TEMPERATURE),
        },
        {},
    ),
    vol.Optional(CONF_MOTOR_COVER): _entities("cover"),
    vol.Optional(CONF_OPEN_RELAY): _entities(_RELAYS),
    vol.Optional(CONF_CLOSE_RELAY): _entities(_RELAYS),
    vol.Optional(CONF_INDOOR_SENSOR): _entities(
        "sensor", SensorDeviceClass.TEMPERATURE
    ),
    vol.Optional(CONF_THERMOSTATS): _entities("climate", multiple=True),
    **_schema({CONF_OPEN_ROOMS: selector.BooleanSelector()}, SHUNT_DEFAULTS),
    vol.Optional(CONF_PUMP): _entities(_RELAYS),
    vol.Optional(CONF_HEAT_SOURCE): _entities(["binary_sensor", *_RELAYS]),
}
CURVE_SCHEMA = _schema(
    {
        CONF_INDOOR_TARGET: _number(5, 30, 0.5, CELSIUS),
        CONF_CURVE_SLOPE: _number(0, 3, 0.05, ""),
        CONF_CURVE_BASE: _number(15, 45, 0.5, CELSIUS),
        CONF_MIN_WATER: _number(5, 60, 0.5, CELSIUS),
        CONF_MAX_WATER: _number(20, 60, 0.5, CELSIUS),
        CONF_INDOOR_INFLUENCE: _number(0, 100, 5, "%"),
        CONF_MAX_BOOST: _number(0, 5, 0.5, CELSIUS),
        CONF_OUTDOOR_HOURS: _number(0, 48, 0.5, "h"),
        CONF_HEATING_LIMIT: _number(5, 40, 0.5, CELSIUS),
    },
    SHUNT_DEFAULTS,
)
MOTOR_SCHEMA = _schema(
    {
        CONF_RUNNING_SECONDS: _number(15, 600, 1, "s"),
        CONF_SETTLE_SECONDS: _number(20, 600, 5, "s"),
        CONF_DEADBAND: _number(0.2, 3, 0.1, CELSIUS),
        CONF_SOURCE_WAIT_MINUTES: _number(0, 15, 0.5, "min"),
        CONF_WATER_FAILSAFE: selector.SelectSelector(
            selector.SelectSelectorConfig(
                options=[FAILSAFE_CLOSED, FAILSAFE_HOLD],
                translation_key=CONF_WATER_FAILSAFE,
            )
        ),
        CONF_EXERCISE_DAYS: _number(0, 60, 1, "d"),
        CONF_SHELLY_SCRIPT: selector.BooleanSelector(),
    },
    SHUNT_DEFAULTS,
)


def _actuators(options: Mapping[str, Any]) -> list[str]:
    """Return everything that an entry switches."""
    keys = (CONF_MOTOR_COVER, CONF_OPEN_RELAY, CONF_CLOSE_RELAY, CONF_PUMP)
    return [*options.get(CONF_VALVES, []), *filter(None, map(options.get, keys))]


def _check_entities(
    handler: SchemaCommonFlowHandler, user_input: dict[str, Any], sensors: list[str]
) -> None:
    """Refuse own entities, and actuators that another entry controls."""
    flow = handler.parent_handler
    actuators = _actuators(user_input)
    if len(set(actuators)) != len(actuators):
        raise SchemaFlowError("same_actuator")
    registry = er.async_get(flow.hass)
    for entity_id in (*actuators, *sensors):
        if (entity := registry.async_get(entity_id)) and entity.platform == DOMAIN:
            # The integration would control itself.
            raise SchemaFlowError("own_entity")
    own_entry_id = (
        None
        if isinstance(flow, SchemaConfigFlowHandler)
        else flow.config_entry.entry_id
    )
    for entry in flow.hass.config_entries.async_entries(DOMAIN):
        if entry.entry_id != own_entry_id and set(actuators) & set(
            _actuators(entry.options)
        ):
            raise SchemaFlowError("valve_in_use")


async def _validate_entities(
    handler: SchemaCommonFlowHandler, user_input: dict[str, Any]
) -> dict[str, Any]:
    """Check the entities of a thermostat."""
    if not user_input[CONF_VALVES]:
        raise SchemaFlowError("no_valves")
    _check_entities(handler, user_input, [user_input[CONF_TEMPERATURE_SENSOR]])
    return {**user_input, CONF_TYPE: TYPE_THERMOSTAT}


async def _validate_shunt(
    handler: SchemaCommonFlowHandler, user_input: dict[str, Any]
) -> dict[str, Any]:
    """Check the entities of a shunt: either a cover or both relays."""
    relays = [CONF_OPEN_RELAY in user_input, CONF_CLOSE_RELAY in user_input]
    if (CONF_MOTOR_COVER in user_input) == any(relays) or any(relays) != all(relays):
        raise SchemaFlowError("motor_outputs")
    sensors = [user_input[CONF_WATER_SENSOR], user_input[CONF_OUTDOOR_SENSOR]]
    if indoor := user_input.get(CONF_INDOOR_SENSOR):
        sensors.append(indoor)
    _check_entities(handler, user_input, sensors)
    return {**user_input, CONF_TYPE: TYPE_SHUNT}


async def _validate_curve(
    _handler: SchemaCommonFlowHandler, user_input: dict[str, Any]
) -> dict[str, Any]:
    """Check that the limits are in order."""
    if user_input[CONF_MIN_WATER] >= user_input[CONF_MAX_WATER]:
        raise SchemaFlowError("water_limits")
    return user_input


async def _validate_control(
    _handler: SchemaCommonFlowHandler, user_input: dict[str, Any]
) -> dict[str, Any]:
    """Check that the limits are in order."""
    low, high = user_input[CONF_MIN_TEMP], user_input[CONF_MAX_TEMP]
    if low >= high or not low <= user_input[CONF_INITIAL_TARGET] <= high:
        raise SchemaFlowError("temperature_limits")
    return user_input


async def _validate_motor(
    handler: SchemaCommonFlowHandler, user_input: dict[str, Any]
) -> dict[str, Any]:
    """Check that the script can be installed."""
    if user_input[CONF_SHELLY_SCRIPT]:
        options = {**SHUNT_DEFAULTS, **handler.options, **user_input}
        try:
            script_settings(handler.parent_handler.hass, options)
        except HomeAssistantError as err:
            raise SchemaFlowError("script_needs_shelly") from err
    return user_input


def _steps(name: dict[Any, Any]) -> dict[str, SchemaFlowFormStep]:
    return {
        TYPE_THERMOSTAT: SchemaFlowFormStep(
            vol.Schema({**name, **ENTITIES_SCHEMA}),
            _validate_entities,
            next_step="control",
        ),
        "control": SchemaFlowFormStep(
            vol.Schema(CONTROL_SCHEMA), _validate_control, next_step="comfort"
        ),
        "comfort": SchemaFlowFormStep(vol.Schema(COMFORT_SCHEMA)),
        TYPE_SHUNT: SchemaFlowFormStep(
            vol.Schema({**name, **SHUNT_SCHEMA}), _validate_shunt, next_step="curve"
        ),
        "curve": SchemaFlowFormStep(
            vol.Schema(CURVE_SCHEMA), _validate_curve, next_step="motor"
        ),
        "motor": SchemaFlowFormStep(vol.Schema(MOTOR_SCHEMA), _validate_motor),
    }


async def _first_options_step(options: dict[str, Any]) -> str:
    return options.get(CONF_TYPE, TYPE_THERMOSTAT)


class FloorHeatingConfigFlow(SchemaConfigFlowHandler, domain=DOMAIN):
    """Handle the config and options flow."""

    config_flow = {
        "user": SchemaFlowMenuStep([TYPE_THERMOSTAT, TYPE_SHUNT]),
        **_steps({vol.Required(CONF_NAME): selector.TextSelector()}),
    }
    options_flow = {
        "init": SchemaFlowFormStep(next_step=_first_options_step),
        **_steps({}),
    }
    options_flow_reloads = True

    def async_config_entry_title(self, options: Mapping[str, Any]) -> str:
        """Return the name given by the user."""
        return options[CONF_NAME]
