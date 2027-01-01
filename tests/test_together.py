"""Run a thermostat and a shunt together, with a simulated room and pipes."""

from datetime import timedelta

import pytest
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from .conftest import CLIMATE, Zone
from .rooms import ROOMS, Room
from .test_shunt import CLOSE, OPEN, OUTDOOR, PUMP, WATER, Plant, plant  # noqa: F401

STEP = 5


@pytest.mark.parametrize("open_rooms", [False, True])
async def test_room_and_water_are_both_right(
    plant,  # noqa: F811
    hass,
    freezer,
    open_rooms,
):
    """The thermostat opens its valve now and then; only then does water flow,
    unless there are other rooms without a thermostat.
    """
    hass.states.async_set("input_boolean.valve", "off")
    zone = Zone(hass, freezer)
    room = Room(*ROOMS["standard"], air=20.5)
    await zone.setup(room.air)
    await plant.setup(
        thermostats=[CLIMATE], pump=PUMP, outdoor=0.0, open_rooms=open_rooms
    )
    shunt = plant.shunt
    temperatures, flowing_water, dangerous = [], [], 0
    flow_time = 0
    for step in range(30 * 3600 // STEP):
        valve = zone.entry.runtime_data.valve_position / 100
        flow = (open_rooms or valve > 0.1) and plant.is_on(PUMP)
        assert not (plant.is_on(OPEN) and plant.is_on(CLOSE))
        for _ in range(STEP):
            shunt.step(plant.is_on(OPEN) - plant.is_on(CLOSE), flow)
        room.step(STEP, valve * flow, 0.0, water=shunt.water)
        plant.set(WATER, shunt.measured)
        if step % 12 == 0:
            await zone.set_temp(round(room.air, 1))
        freezer.tick(timedelta(seconds=STEP))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()

        flow_time = flow_time + STEP if flow else 0
        dangerous += flow and shunt.water > 42
        if step * STEP > 18 * 3600:
            temperatures.append(room.air)
            if flow_time > 240:
                flowing_water.append(shunt.water)
    assert not dangerous
    assert min(temperatures) > 20.8 and max(temperatures) < 21.25
    assert flowing_water
    mean = sum(flowing_water) / len(flowing_water)
    assert abs(mean - 36.5) < 1.5
