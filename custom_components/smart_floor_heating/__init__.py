"""The Smart Floor Heating Thermostat integration."""

from __future__ import annotations

from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import CONF_INVERT, CONF_VALVES, DOMAIN, PLATFORMS
from .controller import (
    FloorHeatingConfigEntry,
    FloorHeatingController,
    async_command_valve,
    get_store,
)

# Sensors of version 0.1 that no longer exist.
OLD_SENSORS = ("hysteresis", "overshoot", "undershoot", "open_delay", "close_delay")


async def async_setup_entry(
    hass: HomeAssistant, entry: FloorHeatingConfigEntry
) -> bool:
    """Set up a thermostat from a config entry."""
    registry = er.async_get(hass)
    for key in OLD_SENSORS:
        if entity_id := registry.async_get_entity_id(
            Platform.SENSOR, DOMAIN, f"{entry.entry_id}_{key}"
        ):
            registry.async_remove(entity_id)

    controller = FloorHeatingController(hass, entry)
    entry.runtime_data = controller
    entry.async_on_unload(controller.async_cancel)
    await controller.async_start()
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: FloorHeatingConfigEntry
) -> bool:
    """Unload a config entry."""
    if unloaded := await hass.config_entries.async_unload_platforms(entry, PLATFORMS):
        await entry.runtime_data.async_stop()
    return unloaded


async def async_remove_entry(
    hass: HomeAssistant, entry: FloorHeatingConfigEntry
) -> None:
    """Close the valves, which nothing controls any more, and forget the data."""
    for entity_id in entry.options[CONF_VALVES]:
        if hass.states.get(entity_id):
            await async_command_valve(
                hass, entity_id, False, entry.options.get(CONF_INVERT, False)
            )
    await get_store(hass, entry.entry_id).async_remove()
