"""Numbers of the Smart Floor Heating Thermostat integration."""

from __future__ import annotations

from homeassistant.components.number import (
    NumberEntity,
    NumberEntityDescription,
    NumberMode,
)
from homeassistant.config_entries import ConfigEntry
from homeassistant.const import EntityCategory, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .const import CONF_CURVE_BASE, CONF_CURVE_SLOPE, CONF_INDOOR_TARGET
from .entity import FloorHeatingEntity
from .shunt_controller import ShuntController

NUMBERS = {
    NumberEntityDescription(
        key=CONF_INDOOR_TARGET,
        translation_key=CONF_INDOOR_TARGET,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=5,
        native_max_value=30,
        native_step=0.5,
    ): lambda curve: curve.indoor_target,
    NumberEntityDescription(
        key=CONF_CURVE_SLOPE,
        translation_key=CONF_CURVE_SLOPE,
        entity_category=EntityCategory.CONFIG,
        native_min_value=0,
        native_max_value=3,
        native_step=0.05,
    ): lambda curve: curve.slope,
    NumberEntityDescription(
        key=CONF_CURVE_BASE,
        translation_key=CONF_CURVE_BASE,
        entity_category=EntityCategory.CONFIG,
        native_unit_of_measurement=UnitOfTemperature.CELSIUS,
        native_min_value=15,
        native_max_value=45,
        native_step=0.5,
    ): lambda curve: curve.base,
}


async def async_setup_entry(
    hass: HomeAssistant,
    entry: ConfigEntry[ShuntController],
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the numbers of a shunt."""
    async_add_entities(
        CurveNumber(entry.runtime_data, description, value_fn)
        for description, value_fn in NUMBERS.items()
    )


class CurveNumber(FloorHeatingEntity, NumberEntity):
    """A setting of the heating curve."""

    _attr_mode = NumberMode.BOX

    def __init__(self, controller, description, value_fn) -> None:
        """Initialise the number."""
        super().__init__(controller, description.key)
        self.entity_description = description
        self._value_fn = value_fn

    @property
    def native_value(self) -> float:
        """Return the setting."""
        return self._value_fn(self.controller.curve)

    async def async_set_native_value(self, value: float) -> None:
        """Change the setting."""
        self.controller.set_curve(self.entity_description.key, value)
