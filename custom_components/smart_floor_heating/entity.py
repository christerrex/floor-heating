"""Base entity for the Smart Floor Heating Thermostat integration."""

from __future__ import annotations

from homeassistant.helpers.device_registry import DeviceInfo
from homeassistant.helpers.entity import Entity

from .const import DOMAIN
from .controller import FloorHeatingController
from .shunt_controller import ShuntController


class FloorHeatingEntity(Entity):
    """An entity that shows the state of the controller."""

    _attr_has_entity_name = True
    _attr_should_poll = False

    def __init__(
        self, controller: FloorHeatingController | ShuntController, key: str
    ) -> None:
        """Initialise the entity."""
        entry = controller.entry
        self.controller = controller
        self._attr_unique_id = f"{entry.entry_id}_{key}"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, entry.entry_id)},
            name=entry.title,
            manufacturer="Smart Floor Heating",
            model=controller.model,
        )

    async def async_added_to_hass(self) -> None:
        """Follow the controller."""
        self.async_on_remove(
            self.controller.async_add_listener(self.async_write_ha_state)
        )
