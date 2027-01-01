"""The Smart Floor Heating Thermostat integration."""

from __future__ import annotations

import logging

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import Platform
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import (
    CONF_INVERT,
    CONF_SHELLY_SCRIPT,
    CONF_TYPE,
    CONF_VALVES,
    DOMAIN,
    SHUNT_PLATFORMS,
    THERMOSTAT_PLATFORMS,
    TYPE_SHUNT,
)
from .controller import FloorHeatingController, async_command_valve, get_store
from .shelly_failsafe import ShellyFailsafe
from .shunt_controller import ShuntController

type AnyController = FloorHeatingController | ShuntController

_LOGGER = logging.getLogger(__name__)

# Sensors of version 0.1 that no longer exist.
OLD_SENSORS = ("hysteresis", "overshoot", "undershoot", "open_delay", "close_delay")


def _is_shunt(entry: ConfigEntry) -> bool:
    return entry.options.get(CONF_TYPE) == TYPE_SHUNT


async def async_setup_entry(
    hass: HomeAssistant, entry: ConfigEntry[AnyController]
) -> bool:
    """Set up a thermostat or a shunt from a config entry."""
    controller: AnyController
    if _is_shunt(entry):
        controller = ShuntController(hass, entry)
        platforms = SHUNT_PLATFORMS
    else:
        registry = er.async_get(hass)
        for key in OLD_SENSORS:
            if entity_id := registry.async_get_entity_id(
                Platform.SENSOR, DOMAIN, f"{entry.entry_id}_{key}"
            ):
                registry.async_remove(entity_id)
        controller = FloorHeatingController(hass, entry)
        platforms = THERMOSTAT_PLATFORMS

    entry.runtime_data = controller
    entry.async_on_unload(controller.async_cancel)
    await controller.async_start()
    await hass.config_entries.async_forward_entry_setups(entry, platforms)
    return True


async def async_unload_entry(
    hass: HomeAssistant, entry: ConfigEntry[AnyController]
) -> bool:
    """Unload a config entry."""
    platforms = SHUNT_PLATFORMS if _is_shunt(entry) else THERMOSTAT_PLATFORMS
    if unloaded := await hass.config_entries.async_unload_platforms(entry, platforms):
        await entry.runtime_data.async_stop()
    return unloaded


async def async_remove_entry(
    hass: HomeAssistant, entry: ConfigEntry[AnyController]
) -> None:
    """Close the valves, which nothing controls any more, and forget the data.

    The motor of a shunt was stopped when the entry was unloaded. The shunt stays
    where it is, because closing it takes minutes.
    """
    for entity_id in entry.options.get(CONF_VALVES, []):
        if hass.states.get(entity_id):
            await async_command_valve(
                hass, entity_id, False, entry.options.get(CONF_INVERT, False)
            )
    if entry.options.get(CONF_SHELLY_SCRIPT):
        failsafe = ShellyFailsafe(hass, entry.options)
        if not await failsafe.async_remove():
            _LOGGER.warning(
                "The failsafe script of %s could not be removed from the Shelly. "
                "Delete it on the web page of the Shelly, or it will control the valve",
                entry.title,
            )
    await get_store(hass, entry.entry_id).async_remove()
