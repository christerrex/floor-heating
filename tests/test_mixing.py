"""Tests of the heating curve and the control of the mixing valve."""

import json

import pytest

from custom_components.smart_floor_heating.mixing import (
    MAX_PULSE,
    HeatingCurve,
    MixingControl,
)

from .plants import Shunt


def curve(**changes):
    values = {
        "base": 25,
        "slope": 0.5,
        "minimum": 20,
        "maximum": 40,
        "indoor_target": 20,
        **changes,
    }
    return HeatingCurve(**values)


def simulate(plant, seconds, *, target=35.0, maximum=40.0, control=None, event=None):
    """Regulate a shunt; return [(time, water, real position)] and the control."""
    control = control or MixingControl(running=plant.running, settle=60, deadband=0.5)
    trace, left, pulse = [], 0.0, 0.0
    control._ready_at = control._tried_end_at = float("-inf")  # Time starts at 0
    control._starved_at = None
    for now in range(seconds):
        if event:
            event(now, plant)
        if left <= 0 and now % 10 == 0:
            if control.calibrated:
                pulse = control.regulate(now, plant.measured, target, maximum)
            else:
                pulse = control.close()
            assert abs(pulse) <= MAX_PULSE
            left = abs(pulse)
        direction = 0.0
        if left > 0:
            direction = min(left, 1) * (1 if pulse > 0 else -1)
            left -= 1
            if left <= 0:
                control.moved(pulse, now, plant.measured)
        plant.step(direction)
        _ = plant.measured  # The sensor follows all the time
        trace.append((now, plant.water, plant.position))
    return trace, control


@pytest.mark.parametrize(
    ("outdoor", "water"), [(20, 25), (10, 30), (0, 35), (-10, 40), (-30, 40), (35, 20)]
)
def test_curve(outdoor, water):
    assert curve().water(outdoor) == water


def test_indoor_target_moves_the_whole_curve():
    for outdoor in (10, 0):
        moved = curve(indoor_target=22).water(outdoor)
        assert moved - curve().water(outdoor) == pytest.approx(3.0)


@pytest.mark.parametrize(
    ("influence", "indoor", "change"),
    [(0, 18, 0), (0.5, 19, 2.5), (1, 19, 5), (1, 10, 5), (1, 20.5, -2.5), (1, None, 0)],
)
def test_indoor_sensor(influence, indoor, change):
    with_sensor = curve(influence=influence)
    assert with_sensor.water(10, indoor) - with_sensor.water(10) == change


def test_boost_only_raises_and_respects_the_limit():
    assert curve().water(10, boost=2) == 32
    assert curve().water(10, boost=-2) == 30
    assert curve().water(-10, boost=2) == 40


@pytest.mark.parametrize("running", [60, 120, 240])
@pytest.mark.parametrize("hot", [45, 55, 70])
@pytest.mark.parametrize("shape", [1.0, 2.0])
def test_reaches_the_temperature(running, hot, shape):
    plant = Shunt(running=running, hot=hot, shape=shape, position=0.0)
    trace, control = simulate(plant, 7200)
    assert all(abs(water - 35) < 1.0 for now, water, _ in trace if now > 3600)
    assert max(water for _, water, _ in trace) < 37
    assert control.position == pytest.approx(plant.position, abs=0.03)


@pytest.mark.parametrize("running", [60, 120, 240])
@pytest.mark.parametrize("hot", [45, 55, 70])
def test_coarse_reports_from_a_shelly_add_on(running, hot):
    plant = Shunt(running=running, hot=hot, position=0.0, threshold=0.5)
    trace, _ = simulate(plant, 4 * 3600)
    assert all(abs(water - 35) < 1.1 for now, water, _ in trace if now > 3600)
    assert max(water for _, water, _ in trace) < 37


@pytest.mark.parametrize(
    "lost", [(0.3, 0.3), (0.5, 0.2), (0.2, 0.5), (1.0, 0.2), (0.2, 1.0)]
)
def test_works_although_the_estimated_position_drifts(lost):
    """The motor loses time at each start, which adds up over many days."""
    plant = Shunt(position=0.0, threshold=0.5, lost=lost)
    control = MixingControl(running=plant.running, settle=60, deadband=0.5)
    wrong = total = 0
    for day in range(4 * 6):
        plant.hot = 50 + 15 * (day % 2)
        target = 30.0 + 3 * (day % 4)
        trace, control = simulate(plant, 4 * 3600, target=target, control=control)
        late = [water for now, water, _ in trace if now > 3600]
        wrong += sum(abs(water - target) > 2 for water in late)
        total += len(late)
    assert wrong / total < 0.03


def test_finds_out_that_the_valve_is_not_at_the_end():
    plant = Shunt(position=0.2)
    control = MixingControl(running=plant.running, settle=60, deadband=0.5)
    control.restore(
        {"travel": 1.1, "gain": 30, "calibrated": True}, trust_position=True
    )
    trace, _ = simulate(plant, 3600, target=38.0, control=control)
    assert abs(trace[-1][1] - 38) < 1

    plant = Shunt(position=0.6, water=44.0)
    control = MixingControl(running=plant.running, settle=60, deadband=0.5)
    control.restore(
        {"travel": -0.1, "gain": 30, "calibrated": True}, trust_position=True
    )
    trace, _ = simulate(plant, 3600, target=30.0, control=control)
    assert abs(trace[-1][1] - 30) < 1


def test_starts_by_finding_the_position():
    plant = Shunt(position=0.8)
    trace, control = simulate(plant, 170)
    assert control.calibrated
    assert min(position for _, _, position in trace) == 0


def test_no_hot_water_does_not_open_the_valve_completely():
    """A heat pump that makes tap water must not cause a hot surge afterwards."""

    def tap_water(now, plant):
        plant.hot = 30.0 if 7200 < now < 9000 else 55.0

    trace, _ = simulate(Shunt(), 5 * 3600, event=tap_water)
    assert max(position for now, _, position in trace if now < 9000) < 0.85
    too_hot = [now for now, water, _ in trace if water > 42]
    assert len(too_hot) < 180
    assert abs(trace[-1][1] - 35) < 1


def test_does_not_hunt():
    """At the right temperature the motor stands still."""
    plant = Shunt()
    _, control = simulate(plant, 7200)
    position = plant.position
    simulate(plant, 3600, control=control)
    assert plant.position == pytest.approx(position, abs=0.02)


def test_closing_ends_with_an_overrun():
    control = MixingControl(running=100, settle=60, deadband=0.5)
    total = 0.0
    while pulse := control.close():
        control.moved(pulse, 0, None)
        total += pulse
    assert total == pytest.approx(-110)
    assert (control.position, control.closed, control.calibrated) == (0, True, True)
    # The overrun does not count when opening again.
    control.moved(50, 0, None)
    assert control.position == 0.5


def test_storage():
    control = MixingControl(running=100, settle=60, deadband=0.5)
    while pulse := control.close():
        control.moved(pulse, 0, None)
    control.moved(30, 0, None)
    control.gain = 44
    data = json.loads(json.dumps(control.as_dict()))

    trusted = MixingControl(running=100, settle=60, deadband=0.5)
    trusted.restore(data, trust_position=True)
    assert (trusted.position, trusted.gain) == (pytest.approx(0.3), 44)
    unsure = MixingControl(running=100, settle=60, deadband=0.5)
    unsure.restore(data, trust_position=False)
    assert (unsure.calibrated, unsure.gain) == (False, 44)
    with pytest.raises(ValueError):
        unsure.restore({**data, "gain": float("nan")}, trust_position=True)
