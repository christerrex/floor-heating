"""Reading of temperature sensors."""

from __future__ import annotations

from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, UnitOfTemperature
from homeassistant.core import State
from homeassistant.util.unit_conversion import TemperatureConverter


def read_temperature(
    state: State | None, plausible: tuple[float, float]
) -> float | None:
    """Return the temperature in °C, None if it is missing or impossible."""
    if state is None:
        return None
    try:
        value = float(state.state)
    except ValueError:
        return None
    unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
    if unit in TemperatureConverter.VALID_UNITS:
        value = TemperatureConverter.convert(value, unit, UnitOfTemperature.CELSIUS)
    low, high = plausible
    return value if low <= value <= high else None  # Also excludes NaN
