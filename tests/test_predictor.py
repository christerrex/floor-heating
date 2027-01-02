"""Tests of the thermal model, the predictive control and the valve estimate."""

import json
import math
import random

import pytest

from custom_components.smart_floor_heating.predictor import PredictiveControl
from custom_components.smart_floor_heating.valve import ValveState, ValveTravel

from .rooms import HOUR, ROOMS, Room, daily

STEP = 30
MIN_PHASE = 360
DAY = 24 * HOUR


def target_at(now):
    """21 °C, but raised by 1 °C on day 8 and by 2 °C on day 10."""
    return {8: 22.0, 9: 20.0, 10: 22.0}.get(int(now // DAY), 21.0)


def simulate(room, *, outdoor=0.0, enabled=True, sun=False, noise=0.0, days=11):
    """Control a room; return a list of (day, temperature, target) and the control."""
    rng = random.Random(1)
    room = Room(*ROOMS[room])
    control = PredictiveControl(hysteresis=0.3, min_phase_seconds=MIN_PHASE)
    control.enabled = enabled
    travel = ValveTravel(180, 180, is_open=False)
    demand, changed, trace = False, -HOUR, []
    for now in range(0, days * DAY, STEP):
        position = travel.position(now)
        noon = sun and 10 < now % DAY / HOUR < 14
        room.step(STEP, position, outdoor + daily(now), 0.4 if noon else 0.0)
        measured = round(room.air + rng.gauss(0, noise), 1)
        target = target_at(now)
        control.advance(now, position, measured, target=target)
        wanted = control.wants_heat(target, measured, demand)
        if wanted != demand and now - changed >= MIN_PHASE:
            demand, changed = wanted, now
            travel.command(wanted, now)
        trace.append((now / DAY, room.air, target))
    return trace, control


def deviation(trace, first, last):
    """Return the RMS deviation from the target between two days."""
    errors = [(air - target) ** 2 for day, air, target in trace if first <= day < last]
    return math.sqrt(sum(errors) / len(errors))


def overshoot(trace, day):
    """Return how far the temperature went above the target on a day."""
    return max(air - target for when, air, target in trace if day <= when < day + 1)


@pytest.mark.parametrize(
    "weather", [{}, {"outdoor": 8.0}, {"sun": True, "noise": 0.05}]
)
@pytest.mark.parametrize("room", ROOMS)
def test_even_temperature_in_different_rooms(room, weather):
    trace, control = simulate(room, **weather)
    fixed, _ = simulate(room, enabled=False, **weather)
    assert control.predictive

    # Steady: close to the target, without offset, and much better than hysteresis.
    assert deviation(trace, 6, 8) < 0.15
    assert deviation(trace, 6, 8) < 0.6 * deviation(fixed, 6, 8)
    steady = [air for day, air, _ in trace if 6 <= day < 8]
    assert abs(sum(steady) / len(steady) - 21) < 0.06

    # Raised target: closes early enough, but still gets there.
    for day in (8, 10):
        assert overshoot(trace, day) < 0.3
        assert overshoot(trace, day) < 0.5 * overshoot(fixed, day)
        reached = [w for w, air, target in trace if w >= day and air > target - 0.2]
        # Slow floors take the last bit carefully rather than overshooting.
        assert (reached[0] - day) * 24 < 8


def test_closes_before_the_target_after_a_long_heating():
    """The more heat the floor has stored, the earlier the valve must close."""

    def closing_temperature(hours):
        control = PredictiveControl(hysteresis=0.3, min_phase_seconds=MIN_PHASE)
        control.advance(0, 0.0, 19.0)
        for now in range(STEP, int(hours * HOUR), STEP):
            control.advance(now, 1.0, None)
        return next(
            temp / 100
            for temp in range(1900, 2200)
            if not control.wants_heat(21.0, temp / 100, True)
        )

    assert closing_temperature(4) < closing_temperature(0.5) - 0.3
    assert closing_temperature(4) < 20.5


def test_learns_the_model_it_is_given():
    control = PredictiveControl(hysteresis=0.3, min_phase_seconds=MIN_PHASE)
    tau, gain, balance = 3.0, 1.5, 0.4
    heat, temp = 0.0, 21.0
    for now in range(0, 4 * DAY, 60):
        position = float(now // (3 * HOUR) % 5 in (0, 2))
        control.advance(now, position, temp)
        temp += gain * (heat - balance) / 60
        heat += (position - heat) / tau / 60
    assert control.tau == tau
    assert control.gain == pytest.approx(gain, rel=0.05)
    assert control.balance == pytest.approx(balance, abs=0.05)
    assert control.heating_rate == pytest.approx(0.9, abs=0.1)
    assert control.cooling_rate == pytest.approx(0.6, abs=0.1)


def simulate_stove(name, power):
    """Light a stove every evening for a week, then never again.

    The target is raised by 1 °C three days later. Return the RMS deviation before
    that, the hours until the room is almost there, the overshoot and the control.
    """
    room = Room(*ROOMS[name])
    control = PredictiveControl(hysteresis=0.3, min_phase_seconds=MIN_PHASE)
    travel = ValveTravel(180, 180, is_open=False)
    demand, changed, trace = False, -HOUR, []
    for now in range(0, 12 * DAY, STEP):
        position = travel.position(now)
        burning = now < 8 * DAY and 17 <= now % DAY / HOUR < 22
        room.step(STEP, position, daily(now), power if burning else 0.0)
        measured = round(room.air, 1)
        target = 22.0 if now >= 11 * DAY else 21.0
        control.advance(now, position, measured, target=target)
        wanted = control.wants_heat(target, measured, demand)
        if wanted != demand and now - changed >= MIN_PHASE:
            demand, changed = wanted, now
            travel.command(wanted, now)
        trace.append((now / DAY, room.air, target))
    rise = next((day - 11 for day, air, _ in trace if day >= 11 and air > 21.8), 1)
    return deviation(trace, 9, 11), rise * 24, overshoot(trace, 11), control


@pytest.mark.parametrize("power", [1.0, 2.5])
@pytest.mark.parametrize("room", ROOMS)
def test_stove_does_not_spoil_the_learning(room, power):
    """Heat from a stove must not be credited to the floor."""
    steady, rise, over, control = simulate_stove(room, power)
    assert steady < 0.12
    assert rise < 5
    assert over < 0.3
    assert control.tau <= 2


@pytest.mark.parametrize("seed", range(4))
@pytest.mark.parametrize("tau", [0.5, 1.5])
def test_weak_floor_in_a_real_room(seed, tau):
    """A room measured by a user, where 0.7.0 let the temperature fall 0.7 °C.

    The floor gives little heat: 0.18 °C per hour between closed and open. In the day,
    the room needed almost no heat. At night, the valve must be open most of the time.
    The sensor flickers between two steps, which looked like a very slow floor.
    """
    rng, target = random.Random(seed), 22.8
    control = PredictiveControl(hysteresis=0.3, min_phase_seconds=MIN_PHASE)
    travel = ValveTravel(180, 180, is_open=False)
    air, heat, demand, changed = target, 0.0, False, -HOUR
    lowest = [target] * 3
    for now in range(0, int(3.5 * DAY), 60):
        clock = (now / HOUR + 11) % 24
        need = 0.62 if clock >= 21.5 or clock < 9.5 else 0.08
        need += 0.06 * math.sin(now / HOUR / 5 + seed)
        position = travel.position(now)
        heat += (position - heat) / tau / 60
        air += 0.18 * (heat - need) / 60
        measured = round(air + rng.gauss(0, 0.02), 1)
        control.advance(now, position, measured, target=target)
        wanted = control.wants_heat(target, measured, demand)
        if wanted != demand and now - changed >= MIN_PHASE:
            demand, changed = wanted, now
            travel.command(wanted, now)
        night = int((now / HOUR - 1) // 24)
        if 0 <= night < 3:
            lowest[night] = min(lowest[night], air)
    # The first night is partly spent with the initial hysteresis.
    assert lowest[0] > target - 0.6
    assert min(lowest[1:]) > target - 0.15


def test_learning_continues_after_other_heat():
    control = PredictiveControl(hysteresis=0.3, min_phase_seconds=MIN_PHASE)

    def progress(first, last, temp):
        """Return how much was learned between two hours."""
        before = control.progress
        for now in range(first * HOUR, last * HOUR + 1, 300):
            control.advance(now, 0.0, temp, target=21.0)
        return control.progress - before

    assert progress(0, 2, 21.5) > 0
    assert progress(2, 5, 21.6) == 0
    assert progress(5, 7, 21.0) == 0
    assert progress(7, 10, 21.0) > 0
    # The pause does not last until the clock has caught up when it is set back.
    progress(10, 11, 22.0)
    control.advance(0, 0.0, 21.0, target=21.0)
    assert progress(0, 6, 21.0) > 0


def test_lowered_target_is_not_other_heat():
    """The cooling after a lowered target is valuable to learn from."""
    control = PredictiveControl(hysteresis=0.3, min_phase_seconds=MIN_PHASE)
    control.advance(0, 0.0, 22.0, target=22.0)
    for now in range(300, 2 * HOUR + 1, 300):
        control.advance(now, 0.0, 21.8, target=20.0)
    assert control.progress == pytest.approx(2 / 12)
    # But a stove that is lit meanwhile is noticed.
    control.advance(2 * HOUR + 300, 0.0, 22.6, target=20.0)
    assert control.progress == pytest.approx(2 / 12)


def test_open_window_does_not_wreck_the_balance():
    control = PredictiveControl(hysteresis=0.3, min_phase_seconds=MIN_PHASE)
    before = control.balance
    temps = [21.0] * 60 + [18.0] * 20 + [20.8] * 60
    for minute, temp in enumerate(temps):
        control.advance(minute * 60, 0.3, temp)
    assert abs(control.balance - before) < 0.4


def test_hysteresis_until_learned_and_when_disabled():
    control = PredictiveControl(hysteresis=0.3, min_phase_seconds=MIN_PHASE)
    control.enabled = False
    assert not control.wants_heat(21.0, 20.8, False)
    assert control.wants_heat(21.0, 20.7, False)
    assert control.wants_heat(21.0, 21.2, True)
    assert not control.wants_heat(21.0, 21.3, True)


def test_state_survives_storage_and_downtime():
    _, control = simulate("standard", days=3)
    copy = PredictiveControl(hysteresis=0.3, min_phase_seconds=MIN_PHASE)
    copy.restore(json.loads(json.dumps(control.as_dict())))
    assert copy.as_dict() == control.as_dict()
    assert copy.predictive
    # The floor cools down while Home Assistant is not running.
    copy.advance(3 * DAY + 12 * HOUR, 0.0, 19.0)
    assert copy.floor_heat < 0.01
    assert copy.balance == control.balance


def test_reset_keeps_the_floor_heat():
    _, control = simulate("standard", days=2)
    heat = control._fits[0].heat
    control.reset()
    assert control.progress == 0
    assert control._fits[0].heat == heat


def test_valve_travel():
    travel = ValveTravel(200, 100, is_open=False)
    assert travel.state(1000) is ValveState.CLOSED
    travel.command(True, 1000)
    assert travel.state(1100) is ValveState.OPENING
    assert travel.position(1100) == 0.5
    # Reversed half way: only half the closing time is needed.
    travel.command(False, 1100)
    assert travel.done_at == 1150
    assert travel.state(1125) is ValveState.CLOSING
    assert travel.position(1125) == 0.25
    assert travel.state(1150) is ValveState.CLOSED


def test_valve_without_travel_time():
    travel = ValveTravel(0, 0, is_open=False)
    travel.command(True, 1000)
    assert (travel.position(1000), travel.state(1000)) == (1.0, ValveState.OPEN)
