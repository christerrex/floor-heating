"""Tests of the config and options flow."""

from homeassistant.config_entries import SOURCE_USER
from homeassistant.data_entry_flow import FlowResultType
import pytest

from custom_components.smart_floor_heating.const import DOMAIN

from .conftest import SENSOR, VALVE

ENTITIES = {"temperature_sensor": SENSOR, "valves": [VALVE], "invert": False}


async def _start(hass, kind="thermostat"):
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    assert flow["type"] is FlowResultType.MENU
    return await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"next_step_id": kind}
    )


async def test_create_with_defaults(hass, zone):
    await zone.set_temp(21)
    flow = await _start(hass)
    configure = hass.config_entries.flow.async_configure
    result = await configure(flow["flow_id"], {"name": "Hall", **ENTITIES})
    assert result["step_id"] == "control"
    result = await configure(
        flow["flow_id"], {"opening_seconds": 240, "failsafe_mode": "open"}
    )
    assert result["step_id"] == "comfort"
    result = await configure(flow["flow_id"], {"comfort_interval_minutes": 120})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["title"] == "Hall"
    assert result["options"]["opening_seconds"] == 240
    assert result["options"]["closing_seconds"] == 180
    assert result["options"]["failsafe_mode"] == "open"
    assert result["options"]["comfort_interval_minutes"] == 120
    assert hass.states.get("climate.hall").state == "heat"


async def test_entity_errors(hass, zone):
    await zone.setup()
    flow = await _start(hass)
    configure = hass.config_entries.flow.async_configure
    result = await configure(
        flow["flow_id"], {"name": "Hall", **ENTITIES, "valves": []}
    )
    assert result["errors"] == {"base": "no_valves"}
    result = await configure(flow["flow_id"], {"name": "Hall", **ENTITIES})
    assert result["errors"] == {"base": "valve_in_use"}


@pytest.mark.parametrize(
    ("data", "error"),
    [
        ({"min_temp": 25, "max_temp": 20}, "temperature_limits"),
        ({"initial_target": 21, "min_temp": 22}, "temperature_limits"),
    ],
)
async def test_control_errors(hass, zone, data, error):
    flow = await _start(hass)
    configure = hass.config_entries.flow.async_configure
    await configure(flow["flow_id"], {"name": "Hall", **ENTITIES})
    result = await configure(flow["flow_id"], data)
    assert result["errors"] == {"base": error}


async def test_options_are_applied(hass, zone):
    await zone.setup()
    configure = hass.config_entries.options.async_configure
    flow = await hass.config_entries.options.async_init(zone.entry.entry_id)
    # Keeping its own valve is not a conflict.
    await configure(flow["flow_id"], ENTITIES)
    await configure(flow["flow_id"], {"initial_hysteresis": 0.5})
    result = await configure(flow["flow_id"], {})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert zone.entry.runtime_data.control.hysteresis == 0.5
