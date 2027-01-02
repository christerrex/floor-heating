"""Sensors of the Smart Floor Heating Thermostat integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorEntityDescription,
    SensorStateClass,
)
from homeassistant.const import (
    PERCENTAGE,
    EntityCategory,
    UnitOfTemperature,
    UnitOfTime,
)
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .controller import FloorHeatingConfigEntry, FloorHeatingController
from .entity import FloorHeatingEntity
from .shelly_failsafe import FailsafeState
from .shunt_controller import ShuntController, ShuntStatus
from .valve import ValveState


@dataclass(frozen=True, kw_only=True)
class FloorHeatingSensorDescription(SensorEntityDescription):
    """Describe a sensor."""

    value_fn: Callable[[FloorHeatingController], float | str | None]


def _percent(value: float | None) -> int | None:
    return None if value is None else round(100 * value)


def _requested_opening(controller: FloorHeatingController) -> int | None:
    # Steps of 5 % keep the number of database rows down.
    value = controller.requested_opening
    return None if value is None else 5 * round(20 * value)


def _predicted_temperature(controller: FloorHeatingController) -> float | None:
    value = controller.predicted_temperature
    return None if value is None else round(value, 1)


def _outdoor_average(controller: ShuntController) -> float | None:
    return None if controller.outdoor is None else round(controller.outdoor, 1)


def _outdoor_day(controller: ShuntController) -> float | None:
    return None if controller.outdoor_day is None else round(controller.outdoor_day, 1)


SENSORS = (
    FloorHeatingSensorDescription(
        key="valve_state",
        translation_key="valve_state",
        device_class=SensorDeviceClass.ENUM,
        options=list(ValveState),
        value_fn=lambda controller: controller.valve_state,
    ),
    FloorHeatingSensorDescription(
        key="valve_position",
        translation_key="valve_position",
        native_unit_of_measurement=PERCENTAGE,
        state_class=SensorStateClass.MEASUREMENT,
        value_fn=lambda controller: controller.valve_position,
    ),
    FloorHeatingSensorDescription(
        key="requested_opening",
        translation_key="requested_opening",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        value_fn=_requested_opening,
    ),
    FloorHeatingSensorDescription(
        key="predicted_temperature",
        translation_key="predicted_temperature",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=_predicted_temperature,
    ),
    FloorHeatingSensorDescription(
        key="floor_heat",
        translation_key="floor_heat",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda controller: _percent(controller.control.floor_heat),
    ),
    FloorHeatingSensorDescription(
        key="balance",
        translation_key="balance",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda controller: _percent(controller.control.balance),
    ),
    FloorHeatingSensorDescription(
        key="learning_progress",
        translation_key="learning_progress",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda controller: _percent(controller.control.progress),
    ),
    FloorHeatingSensorDescription(
        key="heating_rate",
        translation_key="heating_rate",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement="°C/h",
        value_fn=lambda controller: round(controller.control.heating_rate, 2),
    ),
    FloorHeatingSensorDescription(
        key="cooling_rate",
        translation_key="cooling_rate",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        native_unit_of_measurement="°C/h",
        value_fn=lambda controller: round(controller.control.cooling_rate, 2),
    ),
    FloorHeatingSensorDescription(
        key="floor_time_constant",
        translation_key="floor_time_constant",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        device_class=SensorDeviceClass.DURATION,
        native_unit_of_measurement=UnitOfTime.HOURS,
        value_fn=lambda controller: controller.control.tau,
    ),
)


SHUNT_SENSORS = (
    FloorHeatingSensorDescription(
        key="shunt_status",
        translation_key="shunt_status",
        device_class=SensorDeviceClass.ENUM,
        options=list(ShuntStatus),
        value_fn=lambda controller: controller.status,
    ),
    FloorHeatingSensorDescription(
        key="water_target",
        translation_key="water_target",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=lambda controller: round(controller.target, 1),
    ),
    FloorHeatingSensorDescription(
        key="water_temperature",
        translation_key="water_temperature",
        state_class=SensorStateClass.MEASUREMENT,
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        suggested_display_precision=1,
        value_fn=lambda controller: controller.water,
    ),
    FloorHeatingSensorDescription(
        key="shunt_position",
        translation_key="shunt_position",
        state_class=SensorStateClass.MEASUREMENT,
        native_unit_of_measurement=PERCENTAGE,
        value_fn=lambda controller: _percent(controller.control.position),
    ),
    FloorHeatingSensorDescription(
        key="outdoor_average",
        translation_key="outdoor_average",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=_outdoor_average,
    ),
    FloorHeatingSensorDescription(
        key="outdoor_day",
        translation_key="outdoor_day",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        device_class=SensorDeviceClass.TEMPERATURE,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=_outdoor_day,
    ),
    FloorHeatingSensorDescription(
        key="indoor_correction",
        translation_key="indoor_correction",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        device_class=SensorDeviceClass.TEMPERATURE_DELTA,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=lambda controller: round(controller.indoor_correction, 1),
    ),
    FloorHeatingSensorDescription(
        key="thermostat_boost",
        translation_key="thermostat_boost",
        state_class=SensorStateClass.MEASUREMENT,
        entity_category=EntityCategory.DIAGNOSTIC,
        device_class=SensorDeviceClass.TEMPERATURE_DELTA,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        value_fn=lambda controller: round(controller.boost, 1),
    ),
)


FAILSAFE_SENSORS = (
    FloorHeatingSensorDescription(
        key="shelly_failsafe",
        translation_key="shelly_failsafe",
        device_class=SensorDeviceClass.ENUM,
        options=list(FailsafeState),
        entity_category=EntityCategory.DIAGNOSTIC,
        value_fn=lambda controller: controller.failsafe.state,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FloorHeatingConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the sensors."""
    controller = entry.runtime_data
    descriptions = SHUNT_SENSORS if isinstance(controller, ShuntController) else SENSORS
    if isinstance(controller, ShuntController) and controller.script_wanted:
        descriptions += FAILSAFE_SENSORS
    async_add_entities(
        FloorHeatingSensor(controller, description) for description in descriptions
    )


class FloorHeatingSensor(FloorHeatingEntity, SensorEntity):
    """A sensor that shows a value from the controller."""

    entity_description: FloorHeatingSensorDescription

    def __init__(
        self,
        controller: FloorHeatingController,
        description: FloorHeatingSensorDescription,
    ) -> None:
        """Initialise the sensor."""
        super().__init__(controller, description.key)
        self.entity_description = description

    @property
    def native_value(self) -> float | str | None:
        """Return the value."""
        return self.entity_description.value_fn(self.controller)
