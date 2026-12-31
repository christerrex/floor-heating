"""Estimate of the position of a slow valve actuator."""

from __future__ import annotations

from enum import StrEnum


class ValveState(StrEnum):
    """Estimated valve state."""

    OPENING = "opening"
    OPEN = "open"
    CLOSING = "closing"
    CLOSED = "closed"


class ValveTravel:
    """Track a valve that moves linearly between closed (0) and open (1)."""

    def __init__(self, opening: float, closing: float, *, is_open: bool) -> None:
        """Initialise at an end position; travel times are in seconds."""
        self._opening = opening
        self._closing = closing
        self._is_open = is_open
        self._start_position = 1.0 if is_open else 0.0
        self._start = 0.0

    def command(self, is_open: bool, now: float) -> None:
        """Start moving, from wherever the valve is."""
        self._start_position = self.position(now)
        self._start = now
        self._is_open = is_open

    def shift(self, seconds: float) -> None:
        """Follow a correction of the clock."""
        self._start += seconds

    @property
    def done_at(self) -> float:
        """Return when the commanded end position is reached."""
        if self._is_open:
            return self._start + (1 - self._start_position) * self._opening
        return self._start + self._start_position * self._closing

    def position(self, now: float) -> float:
        """Return the estimated position from 0 to 1."""
        if now >= self.done_at:
            return 1.0 if self._is_open else 0.0
        elapsed = max(0.0, now - self._start)
        if self._is_open:
            return self._start_position + elapsed / self._opening
        return self._start_position - elapsed / self._closing

    def state(self, now: float) -> ValveState:
        """Return the estimated state."""
        if now >= self.done_at:
            return ValveState.OPEN if self._is_open else ValveState.CLOSED
        return ValveState.OPENING if self._is_open else ValveState.CLOSING
