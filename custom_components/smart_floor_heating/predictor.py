"""Thermal model of a floor-heated room, and the predictive control built on it.

This module has no Home Assistant dependency. Temperatures are in °C, timestamps
in seconds. Internally, time is counted in hours.

The model has two states. `S` is the heat in the floor: 0 is a floor that has not
been heated for a long time, 1 a floor with the valve open for a long time. `T` is
the room temperature. With the valve position `u` from 0 to 1:

    dS/dt = (u - S) / tau
    dT/dt = gain * (S - balance)

`tau` and `gain` are learned from measurements. `balance`, the opening that keeps
the temperature constant, is the integral part of the control. It is estimated all
the time, because it changes with the weather.
"""

from __future__ import annotations

from collections import deque
from dataclasses import asdict, dataclass
import math
from typing import Any

HOUR = 3600

# Floor time constants, in hours, that compete to explain the measurements.
TAUS = (0.25, 0.5, 0.75, 1.0, 1.5, 2.0, 3.0, 4.0, 6.0, 9.0)
# Assumptions until the room is known.
DEFAULT_TAU = 1.5
DEFAULT_GAIN = 1.0
DEFAULT_BALANCE = 0.3
GAIN_LIMITS = (0.1, 6.0)
BALANCE_LIMITS = (-0.5, 1.2)

# Learning compares the temperature over windows of this length ...
WINDOW_HOURS = 1.0
# ... and starts a new window this often.
WINDOW_STEP_HOURS = 0.5
# Weight kept by old windows for every new one.
FORGET = 0.99
# Windows that hardly differ from the average say nothing about the room.
MIN_EXCITATION = 0.05
# Hours of measurements before the valve is modulated instead of using hysteresis.
LEARNING_HOURS = 12.0
# How strongly the default gain is believed, as a sum of squared deviations.
PRIOR_INFORMATION = 0.1
# Another time constant is only used when it explains the measurements better by this
# many times the noise. Otherwise a few noisy windows could make a fast floor look very
# slow, and the room would get heat much too late.
SWITCH_EVIDENCE = 12.0
# Noise (variance) of a sensor with steps of 0.1 °C, and the fewest windows to compare.
MIN_NOISE = 0.0025
MIN_WINDOWS = 6
# A larger change in one window is caused by something else than the floor.
MAX_WINDOW_CHANGE = 3.0

# In a room that is this much (°C) above the target, something else gives heat, such
# as a stove or the sun. Learning from it would credit the floor with that heat, so
# it pauses until this many hours after the room was last that warm.
FOREIGN_HEAT_MARGIN = 0.5
FOREIGN_HEAT_HOURS = 3.0

# Time constant of the estimate of the balance.
OBSERVER_HOURS = 1.0
# A longer time between two measurements is a gap.
MAX_STEP_HOURS = OBSERVER_HOURS / 3
# Largest measured deviation that is allowed to affect the estimate at once.
MAX_INNOVATION = 0.3
# Time, at least, in which the control tries to remove a deviation. Slow floors get
# half their time constant.
MIN_RESPONSE_HOURS = 0.5
# A model that is wrong must not make the control slower than this.
MAX_RESPONSE_HOURS = 1.0


@dataclass
class _Fit:
    """Regression of temperature change on floor heat, for one time constant."""

    tau: float
    heat: float = 0.0
    heat_sum: float = 0.0  # Integral of the heat over time
    weight: float = 0.0
    mean_x: float = 0.0
    mean_y: float = 0.0
    xx: float = 0.0
    xy: float = 0.0
    yy: float = 0.0

    def advance(self, position: float, hours: float) -> None:
        """Let the floor heat up or cool down."""
        decay = math.exp(-hours / self.tau)
        change = (self.heat - position) * (1 - decay)
        self.heat_sum += position * hours + change * self.tau
        self.heat -= change

    def add(self, x: float, y: float) -> None:
        """Add the floor heat and temperature change of a window."""
        self.weight = self.weight * FORGET + 1
        dx, dy = x - self.mean_x, y - self.mean_y
        self.mean_x += dx / self.weight
        self.mean_y += dy / self.weight
        self.xx = self.xx * FORGET + dx * (x - self.mean_x)
        self.xy = self.xy * FORGET + dx * (y - self.mean_y)
        self.yy = self.yy * FORGET + dy * (y - self.mean_y)

    @property
    def gain(self) -> float:
        """Return the gain, pulled to the default while there is little data."""
        gain = (self.xy + PRIOR_INFORMATION * DEFAULT_GAIN) / (
            self.xx + PRIOR_INFORMATION
        )
        return min(max(gain, GAIN_LIMITS[0]), GAIN_LIMITS[1])

    @property
    def error(self) -> float:
        """Return the unexplained part of the measurements."""
        return self.yy - 2 * self.gain * self.xy + self.gain**2 * self.xx


class PredictiveControl:
    """Learn the room, predict it and decide when the floor needs heat."""

    def __init__(self, *, hysteresis: float, min_phase_seconds: float) -> None:
        """Initialise with the initial hysteresis and the shortest valve phase."""
        self.enabled = True
        self.hysteresis = hysteresis
        # Valve time (hours) that may be owed before the valve is moved.
        self._max_debt = max(min_phase_seconds, 300) / HOUR / 4
        self._last: float | None = None
        # When learning may continue after heat from something else.
        self._foreign_until = -math.inf
        # The target that explains the present temperature.
        self._warm_target: float | None = None
        # Time and valve opening (hours) since the last decision.
        self._pending = (0.0, 0.0)
        self._start()

    def _start(self) -> None:
        self._fits = [_Fit(tau) for tau in TAUS]
        self._active = TAUS.index(DEFAULT_TAU)
        self._observed_hours = 0.0
        self._windows: deque[tuple[float, float, list[float]]] = deque()
        self.balance = DEFAULT_BALANCE
        self._estimate: float | None = None
        self._debt = 0.0

    def reset(self) -> None:
        """Forget everything about the room, but not how warm the floor is."""
        heats = [fit.heat for fit in self._fits]
        self._start()
        for fit, heat in zip(self._fits, heats, strict=True):
            fit.heat = heat

    def assume_heated(self) -> None:
        """Start with a floor that has been heated for a long time."""
        for fit in self._fits:
            fit.heat = 1.0

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON serialisable representation."""
        return {
            "time": self._last,
            "observed_hours": self._observed_hours,
            "balance": self.balance,
            "tau": self.tau,
            "fits": [asdict(fit) for fit in self._fits],
        }

    def restore(self, data: dict[str, Any]) -> None:
        """Restore stored data. The next `advance` catches up the time since then.

        Raises ValueError, KeyError or TypeError, and changes nothing, if the data
        is not usable.
        """
        fits = [_Fit(**fit) for fit in data["fits"]]
        numbers = [data["observed_hours"], data["balance"]]
        numbers += [value for fit in fits for value in asdict(fit).values()]
        if data["time"] is not None:
            numbers.append(data["time"])
        if tuple(fit.tau for fit in fits) != TAUS or data["tau"] not in TAUS:
            raise ValueError("Unknown time constants")
        if not all(math.isfinite(number) for number in numbers):
            raise ValueError("Not a finite number")
        self._fits = fits
        self._active = TAUS.index(data["tau"])
        self._last = data["time"]
        self._observed_hours = data["observed_hours"]
        self.balance = data["balance"]

    # Model values

    @property
    def progress(self) -> float:
        """Return how much of the first learning period has passed, 0 to 1."""
        return min(self._observed_hours / LEARNING_HOURS, 1.0)

    @property
    def predictive(self) -> bool:
        """Return whether the valve is modulated instead of using hysteresis."""
        return self.enabled and self.progress >= 1

    @property
    def tau(self) -> float:
        """Return the time constant of the floor in hours."""
        return self._fits[self._active].tau

    @property
    def gain(self) -> float:
        """Return °C per hour between a cold and a fully heated floor."""
        return self._fits[self._active].gain

    @property
    def floor_heat(self) -> float:
        """Return the heat in the floor, from 0 to 1."""
        return self._fits[self._active].heat

    @property
    def heating_rate(self) -> float:
        """Return °C per hour with a fully heated floor."""
        return self.gain * (1 - self.balance)

    @property
    def cooling_rate(self) -> float:
        """Return the drop in °C per hour with an unheated floor."""
        return self.gain * self.balance

    @property
    def stored_rise(self) -> float:
        """Return the change still to come from heat that is already in the floor.

        This is where the room settles, relative to now, if the valve from now on
        gives exactly the heat that the room loses.
        """
        return self.gain * self.tau * (self.floor_heat - self.balance)

    def settles_at(self, temp: float) -> float:
        """Return the temperature including the heat stored in the floor."""
        return temp + self.stored_rise

    def duty(self, target: float, temp: float) -> float:
        """Return the wanted average valve opening from 0 to 1."""
        response = min(max(self.tau / 2, MIN_RESPONSE_HOURS), MAX_RESPONSE_HOURS)
        missing = target - self.settles_at(temp)
        duty = self.balance + missing / (self.gain * response)
        return min(max(duty, 0.0), 1.0)

    # Measurements

    def advance(
        self,
        now: float,
        position: float,
        temp: float | None,
        *,
        target: float | None = None,
        learn: bool = True,
    ) -> None:
        """Follow the room until now; `position` applies since the last call.

        With a `target`, learning pauses when the room is so warm that something
        else than the floor must be heating it.
        """
        if temp is not None and target is not None:
            self._detect_foreign_heat(now, temp, target)
        last, self._last = self._last, now
        if last is None or now <= last:
            if last is not None and now < last:
                # The clock was set back
                self._windows.clear()
                self._foreign_until = min(
                    self._foreign_until, now + FOREIGN_HEAT_HOURS * HOUR
                )
            return
        hours = (now - last) / HOUR
        for fit in self._fits:
            fit.advance(position, hours)
        self._pending = (self._pending[0] + hours, self._pending[1] + position * hours)
        if temp is None:
            self._estimate = None
            self._windows.clear()
            return
        self._observe(temp, hours)
        if hours > MAX_STEP_HOURS:
            # Not running, or the clock was set forward: unknown what happened.
            self._windows.clear()
        elif learn and self.enabled and now >= self._foreign_until:
            self._observed_hours += hours
            self._learn(temp, now)
        else:
            self._windows.clear()

    def _detect_foreign_heat(self, now: float, temp: float, target: float) -> None:
        """Pause the learning in a room that the floor cannot have made this warm.

        After the target has been lowered, the room is also too warm, but because of
        the floor. The old target therefore applies until the room has cooled down.
        """
        if self._warm_target is None or temp <= target + FOREIGN_HEAT_MARGIN:
            self._warm_target = target
        self._warm_target = max(self._warm_target, target)
        if temp > self._warm_target + FOREIGN_HEAT_MARGIN:
            self._foreign_until = now + FOREIGN_HEAT_HOURS * HOUR

    def _observe(self, temp: float, hours: float) -> None:
        """Correct the balance when the room does not follow the prediction."""
        if self._estimate is None or hours > MAX_STEP_HOURS:
            self._estimate = temp
            return
        self._estimate += self.gain * (self.floor_heat - self.balance) * hours
        error = temp - self._estimate
        self._estimate += min(1.0, 2 * hours / OBSERVER_HOURS) * error
        limited = min(max(error, -MAX_INNOVATION), MAX_INNOVATION)
        balance = self.balance - limited * hours / (self.gain * OBSERVER_HOURS**2)
        self.balance = min(max(balance, BALANCE_LIMITS[0]), BALANCE_LIMITS[1])

    def _learn(self, temp: float, now: float) -> None:
        """Compare what happened during the last window with the floor heat."""
        windows = self._windows
        if windows and now - windows[-1][0] < WINDOW_STEP_HOURS * HOUR:
            return
        windows.append((now, temp, [fit.heat_sum for fit in self._fits]))
        while len(windows) > 1 and now - windows[1][0] >= WINDOW_HOURS * HOUR:
            windows.popleft()
        started, first_temp, sums = windows[0]
        length = (now - started) / HOUR
        change = temp - first_temp
        if length < WINDOW_HOURS or abs(change) > MAX_WINDOW_CHANGE:
            return
        heats = [
            (fit.heat_sum - start) / length
            for fit, start in zip(self._fits, sums, strict=True)
        ]
        active = self._fits[self._active]
        deviation = heats[self._active] - active.mean_x
        if active.weight and abs(deviation) < MIN_EXCITATION:
            return
        for fit, heat in zip(self._fits, heats, strict=True):
            fit.add(heat, change / length)
        best = min(range(len(TAUS)), key=lambda index: self._fits[index].error)
        # Only change the time constant for a clearly better explanation.
        smallest = self._fits[best].error
        noise = max(smallest / max(active.weight - 2, 1), MIN_NOISE)
        if (
            active.weight >= MIN_WINDOWS
            and smallest < 0.9 * active.error
            and active.error - smallest > SWITCH_EVIDENCE * noise
        ):
            self._active = best

    # Control

    def wants_heat(self, target: float, temp: float, demand: bool) -> bool:
        """Return whether the valve should be open; `demand` is the last answer."""
        (hours, given), self._pending = self._pending, (0.0, 0.0)
        if not self.predictive:
            self._debt = 0.0
            if not demand:
                return temp <= target - self.hysteresis
            if self.enabled and self.settles_at(temp) >= target:
                return False
            return temp < target + self.hysteresis

        duty = self.duty(target, temp)
        # What the valve has given too little (positive) or too much (negative).
        limit = 2 * self._max_debt
        self._debt += duty * hours - given
        self._debt = min(max(self._debt, -limit), limit)
        if duty <= 0:
            return False
        if duty >= 1:
            return True
        if demand:
            return self._debt > -self._max_debt
        return self._debt >= self._max_debt
