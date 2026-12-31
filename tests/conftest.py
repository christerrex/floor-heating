"""Fixtures shared by the Home Assistant tests."""

from datetime import timedelta

from homeassistant.config_entries import ConfigEntryState
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
)

from custom_components.smart_floor_heating.const import DEFAULTS, DOMAIN

SENSOR = "sensor.room"
VALVE = "input_boolean.valve"
CLIMATE = "climate.bathroom"


@pytest.fixture(autouse=True)
def _custom_integrations(enable_custom_integrations):
    """Let Home Assistant load the integration."""


class Zone:
    """A configured thermostat with a fake sensor and an input_boolean as valve."""

    def __init__(self, hass, freezer):
        self.hass = hass
        self.freezer = freezer
        self.entry = None

    async def setup(self, temp=21.0, **options):
        """Set up the thermostat; without a temperature the sensor is missing."""
        if temp is not None:
            await self.set_temp(temp)
        self.entry = MockConfigEntry(
            domain=DOMAIN,
            title="Bathroom",
            options={
                **DEFAULTS,
                "name": "Bathroom",
                "temperature_sensor": SENSOR,
                "valves": [VALVE],
                **options,
            },
        )
        self.entry.add_to_hass(self.hass)
        assert await self.hass.config_entries.async_setup(self.entry.entry_id)
        await self.hass.async_block_till_done()
        assert self.entry.state is ConfigEntryState.LOADED

    async def set_temp(self, temp, unit="°C"):
        """Report a room temperature."""
        self.hass.states.async_set(SENSOR, str(temp), {"unit_of_measurement": unit})
        await self.hass.async_block_till_done()

    async def advance(self, **delta):
        """Move time forward and fire the timers that became due."""
        self.freezer.tick(timedelta(**delta))
        async_fire_time_changed(self.hass)
        await self.hass.async_block_till_done()

    async def call(self, domain, service, entity_id=CLIMATE, **data):
        """Call an action."""
        await self.hass.services.async_call(
            domain, service, {"entity_id": entity_id, **data}, blocking=True
        )
        await self.hass.async_block_till_done()

    def state(self, entity_id=CLIMATE):
        """Return a state."""
        return self.hass.states.get(entity_id)

    @property
    def reason(self):
        """Return why the valve is where it is."""
        return self.state().attributes["control_reason"]

    @property
    def is_open(self):
        """Return the state of the actuator."""
        return self.state(VALVE).state == "on"


@pytest.fixture
async def zone(hass, freezer):
    """Return a zone that is not set up yet."""
    assert await async_setup_component(
        hass, "input_boolean", {"input_boolean": {"valve": {}, "valve_2": {}}}
    )
    return Zone(hass, freezer)
