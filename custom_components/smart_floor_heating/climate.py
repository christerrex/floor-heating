"""Climate entity of the Smart Floor Heating Thermostat integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from homeassistant.components.climate import (
    ATTR_HVAC_MODE,
    ClimateEntity,
    ClimateEntityFeature,
    HVACAction,
    HVACMode,
)
from homeassistant.const import ATTR_TEMPERATURE, PRECISION_TENTHS, UnitOfTemperature
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv, entity_platform
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .compat import vol
from .const import (
    ATTR_DURATION,
    SERVICE_CLOSE_VALVE,
    SERVICE_OPEN_VALVE,
    SERVICE_RESET_LEARNING,
    SERVICE_RESUME_AUTOMATIC,
)
from .controller import FloorHeatingConfigEntry, FloorHeatingController, Reason
from .entity import FloorHeatingEntity


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FloorHeatingConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the climate entity and its actions."""
    async_add_entities([FloorHeatingClimate(entry.runtime_data)])

    platform = entity_platform.async_get_current_platform()
    duration = {vol.Optional(ATTR_DURATION): cv.positive_time_period}
    platform.async_register_entity_service(
        SERVICE_OPEN_VALVE, duration, "async_open_valve"
    )
    platform.async_register_entity_service(
        SERVICE_CLOSE_VALVE, duration, "async_close_valve"
    )
    platform.async_register_entity_service(
        SERVICE_RESUME_AUTOMATIC, None, "async_resume_automatic"
    )
    platform.async_register_entity_service(
        SERVICE_RESET_LEARNING, None, "async_reset_learning"
    )


class FloorHeatingClimate(FloorHeatingEntity, ClimateEntity):
    """The thermostat."""

    _attr_name = None
    _attr_translation_key = "thermostat"
    _attr_temperature_unit = UnitOfTemperature.CELSIUS
    _attr_precision = PRECISION_TENTHS
    _attr_target_temperature_step = PRECISION_TENTHS
    _attr_hvac_modes = [HVACMode.HEAT, HVACMode.OFF]
    _attr_supported_features = (
        ClimateEntityFeature.TARGET_TEMPERATURE
        | ClimateEntityFeature.TURN_ON
        | ClimateEntityFeature.TURN_OFF
    )

    def __init__(self, controller: FloorHeatingController) -> None:
        """Initialise the thermostat."""
        super().__init__(controller, "climate")
        self._attr_min_temp = controller.min_temp
        self._attr_max_temp = controller.max_temp

    @property
    def current_temperature(self) -> float | None:
        """Return the room temperature."""
        return self.controller.temperature

    @property
    def target_temperature(self) -> float:
        """Return the target temperature."""
        return self.controller.target

    @property
    def hvac_mode(self) -> HVACMode:
        """Return the mode."""
        return self.controller.hvac_mode

    @property
    def hvac_action(self) -> HVACAction:
        """Return what the thermostat is doing."""
        if self.controller.reason is Reason.SURPLUS_HEAT:
            return HVACAction.IDLE  # The valve is open, but the room gives away heat
        if self.controller.valve_open:
            return HVACAction.HEATING
        if self.controller.hvac_mode == HVACMode.OFF:
            return HVACAction.OFF
        return HVACAction.IDLE

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """Return details about the control decisions."""
        controller = self.controller
        override = controller.override
        return {
            "control_reason": controller.reason,
            "control_method": (
                "predictive" if controller.control.predictive else "hysteresis"
            ),
            "manual_until": override.until if override else None,
            "comfort_cycle_until": controller.comfort_until,
        }

    async def async_set_temperature(self, **kwargs: Any) -> None:
        """Set the target temperature, and optionally the mode."""
        if (temperature := kwargs.get(ATTR_TEMPERATURE)) is not None:
            self.controller.set_target(temperature)
        if (hvac_mode := kwargs.get(ATTR_HVAC_MODE)) is not None:
            self.controller.set_hvac_mode(hvac_mode)

    async def async_set_hvac_mode(self, hvac_mode: HVACMode) -> None:
        """Set the mode."""
        self.controller.set_hvac_mode(hvac_mode)

    async def async_open_valve(self, duration: timedelta | None = None) -> None:
        """Hold the valve open."""
        self.controller.set_override(True, duration)

    async def async_close_valve(self, duration: timedelta | None = None) -> None:
        """Hold the valve closed."""
        self.controller.set_override(False, duration)

    async def async_resume_automatic(self) -> None:
        """Return to automatic control."""
        self.controller.resume_automatic()

    async def async_reset_learning(self) -> None:
        """Forget the learned values."""
        self.controller.reset_learning()
