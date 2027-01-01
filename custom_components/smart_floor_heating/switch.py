"""Switches of the Smart Floor Heating Thermostat integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.components.switch import SwitchEntity, SwitchEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .controller import FloorHeatingConfigEntry, FloorHeatingController
from .entity import FloorHeatingEntity
from .shunt_controller import ShuntController


@dataclass(frozen=True, kw_only=True)
class FloorHeatingSwitchDescription(SwitchEntityDescription):
    """Describe a switch."""

    is_on_fn: Callable[[FloorHeatingController], bool]
    set_fn: Callable[[FloorHeatingController, bool], None]


SWITCHES = (
    FloorHeatingSwitchDescription(
        key="comfort_cycle",
        translation_key="comfort_cycle",
        entity_category=EntityCategory.CONFIG,
        is_on_fn=lambda controller: controller.comfort_enabled,
        set_fn=FloorHeatingController.set_comfort_enabled,
    ),
    FloorHeatingSwitchDescription(
        key="adaptive_hysteresis",
        translation_key="adaptive_hysteresis",
        entity_category=EntityCategory.CONFIG,
        is_on_fn=lambda controller: controller.control.enabled,
        set_fn=FloorHeatingController.set_learning_enabled,
    ),
)

SHUNT_SWITCHES = (
    FloorHeatingSwitchDescription(
        key="heating",
        translation_key="heating",
        is_on_fn=lambda controller: controller.enabled,
        set_fn=ShuntController.set_enabled,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FloorHeatingConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the switches."""
    controller = entry.runtime_data
    descriptions = (
        SHUNT_SWITCHES if isinstance(controller, ShuntController) else SWITCHES
    )
    async_add_entities(
        FloorHeatingSwitch(controller, description) for description in descriptions
    )


class FloorHeatingSwitch(FloorHeatingEntity, SwitchEntity):
    """A switch that enables a function of the controller."""

    entity_description: FloorHeatingSwitchDescription

    def __init__(
        self,
        controller: FloorHeatingController,
        description: FloorHeatingSwitchDescription,
    ) -> None:
        """Initialise the switch."""
        super().__init__(controller, description.key)
        self.entity_description = description

    @property
    def is_on(self) -> bool:
        """Return whether the function is enabled."""
        return self.entity_description.is_on_fn(self.controller)

    async def async_turn_on(self, **kwargs: Any) -> None:
        """Enable the function."""
        self.entity_description.set_fn(self.controller, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        """Disable the function."""
        self.entity_description.set_fn(self.controller, False)
