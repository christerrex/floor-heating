"""Tests of a mixing valve behind a heat pump that runs in short periods."""

import random

import pytest

from custom_components.smart_floor_heating.mixing import (
    HeatSourceControl,
    MixingControl,
)

from .plants import Shunt
from .test_shunt import Plant, plant  # noqa: F401

HOUR = 3600
RETURN = 26.0
# Minutes on and off
FREEZING = ((15, 25), (20, 40))
MILD = ((12, 18), (90, 180))


def schedule(on, off, hours):
    """Return for every second whether the heat pump heats."""
    rng, result = random.Random(1), []
    while len(result) < hours * HOUR:
        result += [True] * int(rng.uniform(*on) * 60)
        result += [False] * int(rng.uniform(*off) * 60)
    return result


def simulate(weather, *, sensor=True, other=28.0, running=120, wait=180, hours=24):
    """Return heat to the floor, the cooling part of it, and the worst excess.

    Without a buffer tank, the hot side soon falls to the temperature of another
    circuit, `other`, when the heat pump stops.
    """
    target = 33.0
    valve = Shunt(
        running=running, hot=30.0, returned=RETURN, position=0.3, threshold=0.5
    )
    control = MixingControl(running=running, settle=60, deadband=0.5)
    source = HeatSourceControl(control, wait)
    left = pulse = heat = cooling = excess = moved = 0.0
    for now, heating in enumerate(schedule(*weather, hours)[: hours * HOUR]):
        valve.hot += ((42 if heating else other) - valve.hot) / (
            120 if heating else 420
        )
        if left <= 0 and now % 10 == 0:
            source.update(now, heating if sensor else None)
            if control.calibrated:
                pulse = source.regulate(now, valve.measured, target, 40.0)
            else:
                pulse = control.close()
            left = abs(pulse)
        direction = 0.0
        if left > 0:
            direction = min(left, 1) * (1 if pulse > 0 else -1)
            left -= 1
            moved += abs(direction)
            if left <= 0:
                control.moved(pulse, now, valve.measured)
        valve.step(direction)
        _ = valve.measured
        if now > 3 * HOUR:
            heat += valve.water - RETURN
            cooling += min(valve.water - RETURN, 0)
            excess = max(excess, valve.water - target)
    seconds = (hours - 3) * HOUR
    return heat / seconds, cooling / seconds, excess, moved / hours


@pytest.mark.parametrize("running", [60, 120, 240])
@pytest.mark.parametrize("weather", [FREEZING, MILD])
@pytest.mark.parametrize("other", [22.0, 28.0])
def test_short_runs_do_not_give_too_hot_water(running, weather, other):
    heat, _, excess, moved = simulate(weather, running=running, other=other)
    _, _, before, moved_before = simulate(
        weather, running=running, other=other, sensor=False
    )
    assert excess < 1.6
    assert before > 2.5
    # Closing in long pauses needs the motor, but only if the other water is colder.
    assert moved < moved_before * (1.25 if other < RETURN else 0.8)
    assert heat > 0


def test_waiting_does_not_delay_the_heat():
    """The valve is already in the right position when the heat pump starts."""
    at_once = simulate(FREEZING, wait=0)[0]
    waiting = simulate(FREEZING, wait=180)[0]
    assert waiting > 0.93 * at_once


def test_a_cold_circuit_does_not_cool_the_floor():
    heat, cooling, _, _ = simulate(MILD, other=22.0)
    _, cooling_before, _, _ = simulate(MILD, other=22.0, sensor=False)
    assert cooling > -0.2
    assert cooling_before < -2
    assert heat > 0.5


def test_a_warm_circuit_is_still_used():
    """Closing the valve would only lose heat, so it must open again."""
    assert simulate(MILD, other=30.0)[0] > 2.5


def _closed_control(position):
    control = MixingControl(running=100, settle=60, deadband=0.5)
    control.restore(
        {"travel": position, "gain": 30, "calibrated": True}, trust_position=True
    )
    return control


def _run(control, source, water, first, last):
    """Carry out all pulses between two times; `water` is a function of position."""
    for now in range(first, last, 10):
        if pulse := source.regulate(now, water(control.position), 33.0, 40.0):
            control.moved(pulse, now, water(control.position))


@pytest.mark.parametrize(("other", "position"), [(20.0, 0.0), (30.0, 0.4)])
def test_closes_only_when_the_other_water_is_colder(other, position):
    control = _closed_control(0.4)
    source = HeatSourceControl(control, 180)
    source.update(0, True)
    source.update(10, False)

    def water(opening):
        return RETURN + opening * (other - RETURN)

    _run(control, source, water, 10, 1200)
    assert control.position == pytest.approx(0.4)
    _run(control, source, water, 1210, 3600)
    assert control.position == pytest.approx(position, abs=0.02)
    assert source.shut_off is (position == 0)
    # It is at the old position soon after the heat pump has started.
    source.update(3600, True)
    _run(control, source, water, 3600, 3680)
    assert control.position == pytest.approx(0.4, abs=0.02)


def test_too_hot_water_is_always_mixed_down():
    control = _closed_control(0.6)
    source = HeatSourceControl(control, 180)
    source.update(0, True)
    source.update(10, False)
    assert source.regulate(20, 45.0, 33.0, 40.0) < 0


async def test_in_home_assistant(plant, hass):  # noqa: F811
    sensor = "binary_sensor.heat_pump"
    hass.states.async_set(sensor, "on")
    await plant.setup(heat_source=sensor)
    await plant.run(900)
    assert plant.status == "regulating"
    position = plant.shunt.position

    hass.states.async_set(sensor, "off")
    plant.shunt.hot = 30.0
    await plant.run(900)
    assert plant.status == "waiting_for_heat"
    assert plant.shunt.position == pytest.approx(position, abs=0.01)

    hass.states.async_set(sensor, "on")
    plant.shunt.hot = 55.0
    await plant.run(170)
    assert plant.status == "regulating"
    assert plant.shunt.position == pytest.approx(position, abs=0.01)
    await plant.run(300)
    assert abs(plant.shunt.water - 36.5) < 1.5

    # Without the sensor, the valve works as before.
    hass.states.async_set(sensor, "unavailable")
    plant.shunt.hot = 45.0
    await plant.run(900)
    assert plant.status == "regulating"
    assert abs(plant.shunt.water - 36.5) < 1.5
