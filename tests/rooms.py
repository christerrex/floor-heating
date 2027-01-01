"""Simulated rooms: a floor slab and a room, each storing heat."""

from dataclasses import dataclass
import math

HOUR = 3600
WATER = 38.0


@dataclass
class Room:
    """Heat transfer coefficients per hour, and the current temperatures."""

    water_to_slab: float
    slab_loss: float
    slab_to_room: float
    room_loss: float
    air: float = 20.0
    slab: float = 21.0

    def step(self, seconds, position, outdoor, gain=0.0, water=WATER):
        """Advance; `gain` is free heat, such as sunshine, in °C per hour."""
        hours = seconds / HOUR
        flow = position * (water - self.slab) * self.water_to_slab
        self.slab += hours * (flow - (self.slab - self.air) * self.slab_loss)
        loss = (self.air - outdoor) * self.room_loss
        self.air += hours * ((self.slab - self.air) * self.slab_to_room - loss + gain)


ROOMS = {
    "standard": (0.35, 0.45, 0.6, 0.075),
    "heavy": (0.14, 0.2, 0.5, 0.05),
    "light": (1.0, 1.5, 0.8, 0.1),
    "leaky": (0.5, 0.5, 0.7, 0.13),
}


def daily(now, amplitude=3.0):
    """Return the outdoor temperature swing over a day."""
    return amplitude * math.sin(2 * math.pi * now / (24 * HOUR))
