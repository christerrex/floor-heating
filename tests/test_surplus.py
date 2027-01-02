"""Tests of circulation in summer, when warm rooms give heat to cooler ones."""

from datetime import timedelta
import math

from homeassistant.helpers import issue_registry as ir
import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.smart_floor_heating.const import DOMAIN

from .conftest import CLIMATE, VALVE, Zone
from .test_shunt import OUTDOOR, PUMP, WATER, Plant, plant  # noqa: F401

SUMMER = {"heated": False, "circulating": True, "water": 23.0}
WINTER = {"heated": True, "circulating": False, "water": 35.0}


@pytest.fixture
async def warm(zone):
    """Return a thermostat at 21 °C in a room of 25 °C that may give away heat."""
    await zone.setup(25.0, surplus_heat=True, comfort_interval_minutes=2880)
    return zone


def supply(zone, **values):
    zone.entry.runtime_data.set_supply(**{**SUMMER, **values})


async def advance(zone, minutes, **values):
    """Let time pass while the shunt repeats its information."""
    for _ in range(minutes):
        supply(zone, **values)
        await zone.advance(minutes=1)


async def test_gives_away_heat_only_above_the_target(warm):
    assert not warm.is_open
    await advance(warm, 1)
    assert (warm.is_open, warm.reason) == (True, "surplus_heat")
    assert warm.state().attributes["hvac_action"] == "idle"
    await warm.set_temp(21.6)
    await advance(warm, 1)
    assert warm.is_open
    await warm.set_temp(21.4)
    await advance(warm, 1)
    assert not warm.is_open
    # It starts again at 1 °C above.
    await warm.set_temp(21.9)
    await advance(warm, 1)
    assert not warm.is_open
    await warm.set_temp(22.0)
    await advance(warm, 1)
    assert warm.is_open


async def test_closes_at_once_when_the_heating_starts(warm):
    await advance(warm, 1)
    assert warm.is_open
    supply(warm, **WINTER)
    await warm.hass.async_block_till_done()
    assert (warm.is_open, warm.reason) == (False, "satisfied")


async def test_closes_when_the_shunt_is_not_heard(warm):
    """A forgotten open valve would heat the room without a limit in autumn."""
    await advance(warm, 1)
    assert warm.is_open
    await warm.advance(minutes=6)
    assert not warm.is_open


@pytest.mark.parametrize(
    "values", [{"circulating": False}, {"water": None}, {"water": 27.5}]
)
async def test_needs_cool_circulating_water(warm, values):
    await advance(warm, 2, **values)
    assert not warm.is_open


async def test_off_and_manual_control_come_first(warm):
    await advance(warm, 1)
    await warm.call(DOMAIN, "close_valve")
    assert not warm.is_open
    await warm.call(DOMAIN, "resume_automatic")
    assert warm.is_open
    await warm.call("climate", "turn_off")
    assert not warm.is_open


async def test_not_without_the_setting(zone):
    await zone.setup(25.0, comfort_interval_minutes=2880)
    await advance(zone, 2)
    assert not zone.is_open


async def test_silent_sensor_is_no_fault_without_heat(warm):
    """The sensor may be silent for long, because an open valve changes little."""
    await advance(warm, 8 * 60)
    assert (warm.is_open, warm.reason) == (True, "surplus_heat")


async def test_cool_room_learns_nothing_wrong_without_heat(zone, hass):
    """A basement that asks for heat all summer: no warning and no learning."""
    await zone.setup(18.0)
    control = zone.entry.runtime_data.control
    gain, hours = control.gain, control._observed_hours
    for _ in range(60):
        await zone.set_temp(18.0)
        await advance(zone, 60, water=19.0)
    assert (zone.is_open, zone.reason) == (True, "heat_demand")
    assert (control.gain, control._observed_hours) == (gain, hours)
    assert control.floor_heat < 0.01
    assert not [key for key in ir.async_get(hass).issues if key[0] == DOMAIN]


async def test_shunt_informs_its_thermostats(plant, hass, freezer):  # noqa: F811
    zone = Zone(hass, freezer)
    hass.states.async_set(VALVE, "off")
    await zone.setup(25.0, surplus_heat=True, comfort_interval_minutes=2880)
    plant.shunt.hot = 24.0
    plant.shunt.returned = 23.0
    await plant.setup(outdoor=22.0, thermostats=[CLIMATE], exercise_days=1)
    await plant.run(200)
    assert plant.status == "no_heating_needed"
    assert zone.reason == "surplus_heat"
    # The exercise of the mixing valve does not close the valve of the room.
    freezer.tick(timedelta(hours=24))
    statuses = set()
    for _ in range(300):
        plant.set("sensor.room", 25.0)
        await plant.run(1)
        statuses.add(plant.status)
    assert "exercise" in statuses
    assert zone.reason in ("surplus_heat", "exercise")

    plant.controller._outdoor_hours = plant.controller._season_hours = 0
    plant.set(OUTDOOR, 5.0)
    await plant.run(30)
    assert zone.reason == "satisfied"
    assert not zone.is_open


async def test_not_with_a_pump_that_stops(plant, hass, freezer):  # noqa: F811
    zone = Zone(hass, freezer)
    hass.states.async_set(VALVE, "off")
    await zone.setup(25.0, surplus_heat=True, comfort_interval_minutes=2880)
    await plant.setup(outdoor=22.0, thermostats=[CLIMATE], pump=PUMP)
    await plant.run(300)
    assert plant.status == "no_heating_needed"
    assert not zone.is_open


async def _house(plant, hass, freezer, surplus):  # noqa: F811
    """Run three summer days: a sunny upper floor and a cool basement."""
    zone = Zone(hass, freezer)
    hass.states.async_set(VALVE, "off")
    upper = {"air": 24.0, "slab": 24.0}
    lower = {"air": 18.0, "slab": 18.0}
    await zone.setup(upper["air"], surplus_heat=surplus, comfort_interval_minutes=2880)
    await plant.setup(outdoor=20.0, thermostats=[CLIMATE], exercise_days=0)
    plant.controller._outdoor_hours = plant.controller._season_hours = 0
    step, water, lowest = 60, 20.0, 99.0
    for minute in range(3 * 24 * 60):
        hours = step / 3600
        sun = max(0.0, math.sin((minute / 60 % 24 - 8) / 10 * math.pi))
        sun = sun if 8 < minute / 60 % 24 < 18 else 0.0
        valve = zone.entry.runtime_data.valve_position / 100
        # The water mixes the return from both floors. The mixing valve is closed.
        water += (valve * upper["slab"] + lower["slab"]) / (valve + 1) - water
        for floor, opening, ground, gain in (
            (upper, valve, 20.0, 0.9 * sun),
            (lower, 1.0, 14.0, 0.0),
        ):
            floor["slab"] += hours * (
                opening * (water - floor["slab"]) * 0.35
                - (floor["slab"] - floor["air"]) * 0.45
                + gain
            )
            floor["air"] += hours * (
                (floor["slab"] - floor["air"]) * 0.6
                - (floor["air"] - ground) * 0.05
                + gain / 2
            )
        plant.set(WATER, round(water, 1))
        plant.set("sensor.room", round(upper["air"], 1))
        freezer.tick(timedelta(seconds=step))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        lowest = min(lowest, upper["air"])
    return upper["air"], lower["air"], lowest


@pytest.mark.parametrize("surplus", [False, True])
async def test_heat_moves_to_the_basement(plant, hass, freezer, surplus):  # noqa: F811
    upper, lower, lowest = await _house(plant, hass, freezer, surplus)
    # Never so cold that the floor would need heat again.
    assert lowest > 21
    if surplus:
        assert upper < 23.5 and lower > 19.5
    else:
        assert upper > 26.5 and lower < 16
