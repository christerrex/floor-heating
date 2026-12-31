"""Config and options flow of the Smart Floor Heating Thermostat integration."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.const import CONF_NAME, UnitOfTemperature
from homeassistant.helpers import entity_registry as er, selector
from homeassistant.helpers.schema_config_entry_flow import (
    SchemaCommonFlowHandler,
    SchemaConfigFlowHandler,
    SchemaFlowError,
    SchemaFlowFormStep,
)

from .compat import vol
from .const import (
    CONF_CLOSING_SECONDS,
    CONF_COMFORT_INTERVAL_MINUTES,
    CONF_COMFORT_MAX_EXCESS,
    CONF_COMFORT_OPEN_MINUTES,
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
    CONF_TEMPERATURE_SENSOR,
    CONF_VALVES,
    DEFAULTS,
    DOMAIN,
    FAILSAFE_CLOSED,
    FAILSAFE_OPEN,
)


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


def _schema(fields: dict[str, selector.Selector]) -> dict[Any, Any]:
    return {
        vol.Required(key, default=DEFAULTS[key])
        if key in DEFAULTS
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
    }
)
COMFORT_SCHEMA = _schema(
    {
        CONF_COMFORT_INTERVAL_MINUTES: _number(10, 2880, 1, "min"),
        CONF_COMFORT_OPEN_MINUTES: _number(1, 480, 1, "min"),
        CONF_COMFORT_MAX_EXCESS: _number(0, 5, 0.1, CELSIUS),
        CONF_MANUAL_MINUTES: _number(1, 1440, 1, "min"),
    }
)


async def _validate_entities(
    handler: SchemaCommonFlowHandler, user_input: dict[str, Any]
) -> dict[str, Any]:
    """Require valves that no other thermostat of this integration controls."""
    valves = set(user_input[CONF_VALVES])
    if not valves:
        raise SchemaFlowError("no_valves")
    flow = handler.parent_handler
    registry = er.async_get(flow.hass)
    for entity_id in (*valves, user_input[CONF_TEMPERATURE_SENSOR]):
        if (entity := registry.async_get(entity_id)) and entity.platform == DOMAIN:
            # The thermostat would control itself.
            raise SchemaFlowError("own_entity")
    own_entry_id = (
        None
        if isinstance(flow, SchemaConfigFlowHandler)
        else flow.config_entry.entry_id
    )
    for entry in flow.hass.config_entries.async_entries(DOMAIN):
        if entry.entry_id != own_entry_id and valves & set(entry.options[CONF_VALVES]):
            raise SchemaFlowError("valve_in_use")
    return user_input


async def _validate_control(
    _handler: SchemaCommonFlowHandler, user_input: dict[str, Any]
) -> dict[str, Any]:
    """Check that the limits are in order."""
    low, high = user_input[CONF_MIN_TEMP], user_input[CONF_MAX_TEMP]
    if low >= high or not low <= user_input[CONF_INITIAL_TARGET] <= high:
        raise SchemaFlowError("temperature_limits")
    return user_input


def _steps(first: str, first_schema: dict[Any, Any]) -> dict[str, SchemaFlowFormStep]:
    return {
        first: SchemaFlowFormStep(
            vol.Schema(first_schema), _validate_entities, next_step="control"
        ),
        "control": SchemaFlowFormStep(
            vol.Schema(CONTROL_SCHEMA), _validate_control, next_step="comfort"
        ),
        "comfort": SchemaFlowFormStep(vol.Schema(COMFORT_SCHEMA)),
    }


class FloorHeatingConfigFlow(SchemaConfigFlowHandler, domain=DOMAIN):
    """Handle the config and options flow."""

    config_flow = _steps(
        "user", {vol.Required(CONF_NAME): selector.TextSelector(), **ENTITIES_SCHEMA}
    )
    options_flow = _steps("init", ENTITIES_SCHEMA)
    options_flow_reloads = True

    def async_config_entry_title(self, options: Mapping[str, Any]) -> str:
        """Return the name given by the user."""
        return options[CONF_NAME]
