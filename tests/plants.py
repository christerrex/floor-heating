"""Simulated mixing valve with a 3-point motor, a pipe and a slow sensor."""

from dataclasses import dataclass, field


@dataclass
class Shunt:
    """Mix hot water with return water; the sensor reports steps of 0.1 °C.

    With a `threshold`, it only reports larger changes, like a Shelly Plus Add-on.
    """

    running: float = 120.0
    hot: float = 55.0
    returned: float = 27.0
    sensor_lag: float = 25.0
    delay: int = 8
    shape: float = 1.0
    position: float = 0.5
    water: float = 27.0
    threshold: float = 0.0
    # Seconds that the motor loses at each start, for opening and closing.
    lost: tuple[float, float] = (0.0, 0.0)
    losing: float = 0.0
    direction: int = 0
    reported: float = 27.0
    pipe: list[float] = field(default_factory=list)

    @property
    def mixed(self):
        """Return the temperature right after the valve."""
        return self.returned + self.position**self.shape * (self.hot - self.returned)

    @property
    def measured(self):
        """Return what the sensor reports."""
        water = round(self.water, 1)
        if abs(water - self.reported) >= self.threshold:
            self.reported = water
        return self.reported

    def step(self, direction, flow=True):
        """Advance one second; `direction` is 1 for opening and -1 for closing."""
        sign = (direction > 0) - (direction < 0)
        if sign and sign != self.direction:
            self.losing = self.lost[0] if sign > 0 else self.lost[1]
        self.direction = sign
        late = min(abs(direction), self.losing)
        self.losing -= late
        direction -= sign * late
        self.position = min(max(self.position + direction / self.running, 0), 1)
        if flow:
            self.pipe.append(self.mixed)
            if len(self.pipe) > self.delay:
                self.water += (self.pipe.pop(0) - self.water) / self.sensor_lag
        else:
            self.water += (22 - self.water) / 3600
