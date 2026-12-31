"""Run the whole integration in a simulated room."""

import pytest

from .rooms import ROOMS, Room

STEP_MINUTES = 1


async def run(zone, room, hours, outdoor):
    """Run for some hours; return the temperatures and control reasons."""
    controller = zone.entry.runtime_data
    temps, reasons = [], []
    for _ in range(hours * 60 // STEP_MINUTES):
        room.step(STEP_MINUTES * 60, controller.valve_position / 100, outdoor)
        await zone.set_temp(round(room.air, 1))
        await zone.advance(minutes=STEP_MINUTES)
        temps.append(room.air)
        reasons.append(zone.reason)
    return temps, reasons


async def test_steady_and_raised_target(zone):
    """The behaviour of the control must survive the way through Home Assistant."""
    room = Room(*ROOMS["standard"])
    await zone.setup(room.air)
    await run(zone, room, 36, 0.0)
    steady, reasons = await run(zone, room, 12, 0.0)
    assert min(steady) > 20.8 and max(steady) < 21.2
    assert "comfort_cycle" not in reasons

    await zone.call("climate", "set_temperature", temperature=22)
    raised, _ = await run(zone, room, 12, 0.0)
    assert max(raised) < 22.25
    assert min(raised[-120:]) > 21.8


@pytest.mark.parametrize("interval", [60, 240])
async def test_comfort_cycles_stay_within_limit(zone, interval):
    """In mild weather the cycles heat the room, but only up to the limit."""
    room = Room(*ROOMS["standard"], air=21.0)
    await zone.setup(room.air, comfort_interval_minutes=interval)
    temps, reasons = await run(zone, room, 48, 14.0)
    assert reasons.count("comfort_cycle") > 20
    assert max(temps) < 22.0
    assert min(temps) > 20.6
