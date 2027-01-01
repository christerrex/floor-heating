"""Buttons of the Smart Floor Heating Thermostat integration."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass

from homeassistant.components.button import ButtonEntity, ButtonEntityDescription
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from .controller import FloorHeatingConfigEntry, FloorHeatingController
from .entity import FloorHeatingEntity
from .shunt_controller import ShuntController


@dataclass(frozen=True, kw_only=True)
class FloorHeatingButtonDescription(ButtonEntityDescription):
    """Describe a button."""

    press_fn: Callable[[FloorHeatingController], None]


BUTTONS = (
    FloorHeatingButtonDescription(
        key="open_valve",
        translation_key="open_valve",
        press_fn=lambda controller: controller.set_override(
            True, controller.manual_duration
        ),
    ),
    FloorHeatingButtonDescription(
        key="close_valve",
        translation_key="close_valve",
        press_fn=lambda controller: controller.set_override(
            False, controller.manual_duration
        ),
    ),
    FloorHeatingButtonDescription(
        key="resume_automatic",
        translation_key="resume_automatic",
        press_fn=FloorHeatingController.resume_automatic,
    ),
    FloorHeatingButtonDescription(
        key="reset_learning",
        translation_key="reset_learning",
        entity_category=EntityCategory.CONFIG,
        press_fn=FloorHeatingController.reset_learning,
    ),
)

SHUNT_BUTTONS = (
    FloorHeatingButtonDescription(
        key="calibrate",
        translation_key="calibrate",
        entity_category=EntityCategory.CONFIG,
        press_fn=ShuntController.recalibrate,
    ),
)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: FloorHeatingConfigEntry,
    async_add_entities: AddConfigEntryEntitiesCallback,
) -> None:
    """Set up the buttons."""
    controller = entry.runtime_data
    descriptions = SHUNT_BUTTONS if isinstance(controller, ShuntController) else BUTTONS
    async_add_entities(
        FloorHeatingButton(controller, description) for description in descriptions
    )


class FloorHeatingButton(FloorHeatingEntity, ButtonEntity):
    """A button that sends a command to the controller."""

    entity_description: FloorHeatingButtonDescription

    def __init__(
        self,
        controller: FloorHeatingController,
        description: FloorHeatingButtonDescription,
    ) -> None:
        """Initialise the button."""
        super().__init__(controller, description.key)
        self.entity_description = description

    async def async_press(self) -> None:
        """Send the command."""
        self.entity_description.press_fn(self.controller)
