"""Heating curve and control of a mixing valve (shunt) with a 3-point motor.

This module has no Home Assistant dependency. Temperatures are in °C, times in
seconds and valve positions from 0 (closed, no hot water) to 1 (fully open).
"""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any

# The curve is defined at this outdoor temperature and desired indoor temperature.
REFERENCE = 20.0
# °C of water temperature per °C of indoor deviation, at 100 % indoor influence.
INDOOR_GAIN = 5.0
# Largest change of the water temperature caused by the indoor sensor.
MAX_INDOOR_CORRECTION = 5.0

# °C of water temperature between a closed and an open valve, until it is learned.
DEFAULT_GAIN = 30.0
GAIN_LIMITS = (10.0, 120.0)
# Part of the calculated correction that is made in one step.
CORRECTION = 0.5
# Largest step, as part of the full travel.
MAX_STEP = 0.2
# One pulse never lasts longer, so that the relay can have a short safety timer.
MAX_PULSE = 30.0
# The motor does not react reliably to shorter pulses.
MIN_PULSE = 1.0
# The motor runs this much too far at the ends, to be sure that they are reached.
OVERRUN = 0.1
# The estimated position drifts, because the motor loses a little time at each start.
# If the temperature is wrong at an estimated end, the motor tries to go on this often.
END_RETRY = 300.0
# If that changes the temperature by this much (°C), the end was not reached, and the
# estimate is moved this far from the end.
DRIFT_EFFECT = 1.0
DRIFT_CORRECTION = 0.3
# Above the highest temperature, the valve is corrected with shorter pauses.
URGENT_PAUSE = 15.0
# Smallest step that says something about the gain.
MIN_LEARNING_STEP = 0.02
# After this many openings with almost no effect, there is no hot water to mix in.
MAX_POOR_RESPONSES = 3
# When the heat source has been off for this long, closing the valve is tried.
PROBE_AFTER = 1200.0
# Time for the water to settle after that, and the change (°C) that counts.
PROBE_SETTLE = 120.0
PROBE_CHANGE = 0.4
# When closing did not help, it is not tried again for this long, to spare the motor.
PROBE_RETRY = 21600.0
# Without hot water, one more step is tried this often.
RETRY_SECONDS = 900.0


@dataclass
class HeatingCurve:
    """Water temperature as a function of the outdoor temperature."""

    base: float
    slope: float
    minimum: float
    maximum: float
    indoor_target: float
    influence: float = 0.0

    def indoor_correction(self, indoor: float | None) -> float:
        """Return the change caused by a room that is too cold or too warm."""
        if indoor is None:
            return 0.0
        change = self.influence * INDOOR_GAIN * (self.indoor_target - indoor)
        return min(max(change, -MAX_INDOOR_CORRECTION), MAX_INDOOR_CORRECTION)

    def water(
        self, outdoor: float, indoor: float | None = None, boost: float = 0.0
    ) -> float:
        """Return the wanted water temperature.

        A higher indoor temperature needs warmer water by the same amount, and also
        makes the house lose more heat. Therefore it moves the curve by 1 + slope.
        `boost` is what rooms with thermostats need in addition; it only raises.
        """
        water = (
            self.base
            + self.slope * (REFERENCE - outdoor)
            + (1 + self.slope) * (self.indoor_target - REFERENCE)
            + self.indoor_correction(indoor)
            + max(boost, 0.0)
        )
        return min(max(water, self.minimum), self.maximum)


class MixingControl:
    """Estimate the position of the valve and decide how to move it."""

    def __init__(self, *, running: float, settle: float, deadband: float) -> None:
        """Initialise with the time for full travel and for the water to settle."""
        self._running = running
        self._settle = settle
        self._deadband = deadband
        # From -OVERRUN to 1 + OVERRUN; outside 0 to 1 the end is surely reached.
        # An unknown position counts as open, so that it is closed completely.
        self._travel = 1.0
        self.calibrated = False
        self.gain = DEFAULT_GAIN
        self._ready_at = -math.inf
        self._last_move: tuple[float, float] | None = None  # Change, temperature
        self._tried_end_at = -math.inf
        self._end_try: tuple[int, float] | None = None  # Direction, temperature
        self._poor_responses = 0
        self._starved_at: tuple[float, float] | None = None  # Time, temperature

    # State

    @property
    def position(self) -> float:
        """Return the estimated position from 0 to 1."""
        return min(max(self._travel, 0.0), 1.0)

    @property
    def closed(self) -> bool:
        """Return whether the valve has surely reached the closed end."""
        return self._travel <= -OVERRUN + 1e-6

    @property
    def starved(self) -> bool:
        """Return whether opening more does not help: there is no hot water."""
        return self._starved_at is not None

    def as_dict(self) -> dict[str, Any]:
        """Return a JSON serialisable representation."""
        return {
            "travel": self._travel,
            "calibrated": self.calibrated,
            "gain": self.gain,
        }

    def restore(self, data: dict[str, Any], *, trust_position: bool) -> None:
        """Restore stored data; raise ValueError, KeyError or TypeError if damaged."""
        travel, gain = float(data["travel"]), float(data["gain"])
        if not (math.isfinite(travel) and math.isfinite(gain)):
            raise ValueError("Not a finite number")
        self.gain = min(max(gain, GAIN_LIMITS[0]), GAIN_LIMITS[1])
        if trust_position and data["calibrated"]:
            self._travel = min(max(travel, -OVERRUN), 1 + OVERRUN)
            self.calibrated = True

    def recalibrate(self) -> None:
        """Do not trust the position until the valve has been closed completely."""
        self._travel = 1.0
        self.calibrated = False
        self._last_move = None
        self._end_try = None

    # Movement

    def moved(self, seconds: float, now: float, water: float | None) -> None:
        """Register a finished movement; negative seconds are closing."""
        before = self.position
        # At an end, the motor stood still during the overrun.
        start = max(self._travel, 0.0) if seconds > 0 else min(self._travel, 1.0)
        travel = start + seconds / self._running
        self._travel = min(max(travel, -OVERRUN), 1 + OVERRUN)
        if self.closed:
            self.calibrated = True
        change = self.position - before
        self._last_move = None if water is None else (change, water)
        self._ready_at = now + self._settle

    def pause(self, until: float) -> None:
        """Wait, for example until flowing water has reached the sensor."""
        self._ready_at = max(self._ready_at, until)
        self._last_move = None
        self._end_try = None

    def close(self) -> float:
        """Return the next pulse that closes the valve completely, 0 when done."""
        self._starved_at = None
        self._poor_responses = 0
        if self.closed:
            return 0.0
        seconds = (min(self._travel, 1.0) + OVERRUN) * self._running
        return -min(max(seconds, MIN_PULSE), MAX_PULSE)

    def move_to(self, position: float) -> float:
        """Return the next pulse towards a position, 0 when it is reached."""
        seconds = (position - self.position) * self._running
        if abs(seconds) < MIN_PULSE:
            return 0.0
        return math.copysign(min(abs(seconds), MAX_PULSE), seconds)

    def regulate(
        self,
        now: float,
        water: float,
        target: float,
        maximum: float,
        *,
        may_open: bool = True,
    ) -> float:
        """Return the next pulse in seconds, negative for closing, 0 for none.

        With `may_open` False, the hot water is known to be missing or not there yet.
        Nothing is then learned from the temperature, which changes by itself.
        """
        if not may_open:
            self._last_move = self._end_try = None
            self._poor_responses = 0
            self._starved_at = None
        too_hot = water > maximum
        ready_at = self._ready_at
        if too_hot:
            ready_at = min(ready_at, ready_at - self._settle + URGENT_PAUSE)
        if now < ready_at:
            return 0.0
        if now >= self._ready_at:
            self._learn(now, water)

        error = target - water
        if abs(error) <= self._deadband and not too_hot:
            return 0.0
        if error > 0 and not may_open:
            return 0.0
        if error > 0 and self._waits_for_heat(now, water):
            return 0.0
        step = error / self.gain * (1.0 if too_hot else CORRECTION)
        step = min(max(step, -MAX_STEP), MAX_STEP)
        seconds = min(max(abs(step) * self._running, MIN_PULSE), MAX_PULSE)
        if step > 0:
            room = (1 + OVERRUN - self._travel) * self._running
        else:
            room = (self._travel + OVERRUN) * self._running
        seconds = min(seconds, room)
        if seconds < MIN_PULSE / 2:
            return self._try_end(now, 1 if step > 0 else -1, water, END_RETRY)
        return math.copysign(seconds, step)

    def still_too_hot(self, now: float, water: float) -> float:
        """Return a pulse that closes a valve which should already be closed."""
        return self._try_end(now, -1, water, self._settle)

    def _try_end(self, now: float, direction: int, water: float, wait: float) -> float:
        """Go on at an end that may not have been reached. Limit switches stop it."""
        if now - self._tried_end_at < wait:
            return 0.0
        self._tried_end_at = now
        self._end_try = (direction, water)
        seconds = min(max(OVERRUN * self._running, MIN_PULSE), MAX_PULSE)
        return direction * seconds

    def _correct_drift(self, water: float) -> None:
        """Move the estimate from the end if the valve was not there."""
        if self._end_try is None:
            return
        (direction, before), self._end_try = self._end_try, None
        if direction * (water - before) >= DRIFT_EFFECT:
            self._travel = self.position - direction * DRIFT_CORRECTION
            self._tried_end_at = -math.inf

    def _learn(self, now: float, water: float) -> None:
        """Compare the effect of the last movement with the expected effect."""
        self._correct_drift(water)
        if self._last_move is None:
            return
        (change, before), self._last_move = self._last_move, None
        if abs(change) < MIN_LEARNING_STEP:
            return
        effect = (water - before) / change
        if effect < self.gain / 4:
            # The temperature of the hot water changes, or there is none.
            if change > 0:
                self._poor_responses += 1
                if self._poor_responses >= MAX_POOR_RESPONSES:
                    self._starved_at = (now, water)
            return
        self._poor_responses = 0
        self._starved_at = None
        effect = min(effect, self.gain * 2)
        gain = self.gain + 0.3 * (effect - self.gain)
        self.gain = min(max(gain, GAIN_LIMITS[0]), GAIN_LIMITS[1])

    def _waits_for_heat(self, now: float, water: float) -> bool:
        """Return whether to stop opening because there is no hot water.

        An open valve would let through far too hot water when the heat returns,
        for example after a heat pump has made tap water.
        """
        if self._starved_at is None:
            return False
        since, temperature = self._starved_at
        if water < temperature:
            self._starved_at = (since, water)
        if water > temperature + 1 or now - since >= RETRY_SECONDS:
            self._starved_at = None
            self._poor_responses = MAX_POOR_RESPONSES - 1
            return False
        return True


class HeatSourceControl:
    """Adapt the control to a heat source that runs in short periods.

    The valve keeps its position while the source is off, so the right amount of hot
    water flows as soon as it starts again. Without this, the valve would open more and
    more during the pause, and let through too hot water afterwards.

    During a long pause, water from another circuit may be colder than the floor. Only
    the supply temperature is known, so the valve is closed as a test: if the water gets
    colder, the other circuit was warmer than the floor, and the valve opens again.
    """

    def __init__(self, control: MixingControl, wait: float) -> None:
        """Initialise with the time from start until hot water has arrived."""
        self._control = control
        self._wait = wait
        self._heating: bool | None = None
        self._since = -math.inf
        self._resume: float | None = None  # Position before the valve was closed
        self._before = 0.0
        self._judge_at: float | None = None
        self._rejected = False
        self._next_probe = -math.inf

    @property
    def paused(self) -> bool:
        """Return whether the heat source is known to be off."""
        return self._heating is False

    @property
    def shut_off(self) -> bool:
        """Return whether the valve is closed because other water is too cold."""
        return self.paused and self._resume is not None and not self._rejected

    def update(self, now: float, heating: bool | None) -> None:
        """Receive whether the source is heating, None if it is not known."""
        if heating == self._heating:
            return
        # After a start of Home Assistant, a running source is assumed to be warm.
        known = self._heating is not None
        self._heating = heating
        self._since = now if known or not heating else -math.inf
        self._judge_at = None
        self._rejected = False

    def regulate(
        self, now: float, water: float, target: float, maximum: float
    ) -> float:
        """Return the next pulse of the valve."""
        control = self._control
        elapsed = now - self._since
        too_hot = water > maximum
        if (
            self.paused
            and not too_hot
            and elapsed >= PROBE_AFTER
            and (now >= self._next_probe or self._resume is not None)
        ):
            return self._probe(now, water)
        if self._resume is not None and not too_hot:
            # Hot water is on its way: go back to where the valve was.
            if pulse := control.move_to(self._resume):
                return pulse
            self._resume = None
        arrived = not self.paused and (self._heating is None or elapsed >= self._wait)
        return control.regulate(now, water, target, maximum, may_open=arrived)

    def _probe(self, now: float, water: float) -> float:
        """Close the valve, and open it again if that makes the water colder."""
        control = self._control
        if self._rejected:
            if self._resume is None:
                return 0.0
            if pulse := control.move_to(self._resume):
                return pulse
            self._resume = None
            return 0.0
        if self._resume is None:
            self._resume, self._before = control.position, water
        if pulse := control.close():
            return pulse
        if self._judge_at is None:
            self._judge_at = now + PROBE_SETTLE
        elif now >= self._judge_at:
            self._judge_at = math.inf  # Only judged once
            if water <= self._before - PROBE_CHANGE:
                self._rejected = True
                self._next_probe = now + PROBE_RETRY
        return 0.0
