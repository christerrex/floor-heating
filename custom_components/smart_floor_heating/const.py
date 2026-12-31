"""Constants for the Smart Floor Heating Thermostat integration."""

from datetime import timedelta

from homeassistant.const import Platform

DOMAIN = "smart_floor_heating"
PLATFORMS = [Platform.BUTTON, Platform.CLIMATE, Platform.SENSOR, Platform.SWITCH]

# Configuration keys. Temperatures are in °C; units of time are in the key names.
CONF_TEMPERATURE_SENSOR = "temperature_sensor"
CONF_VALVES = "valves"
CONF_INVERT = "invert"
CONF_INITIAL_TARGET = "initial_target"
CONF_MIN_TEMP = "min_temp"
CONF_MAX_TEMP = "max_temp"
CONF_INITIAL_HYSTERESIS = "initial_hysteresis"
CONF_OPENING_SECONDS = "opening_seconds"
CONF_CLOSING_SECONDS = "closing_seconds"
CONF_MIN_CYCLE_MINUTES = "min_cycle_minutes"
CONF_COMFORT_INTERVAL_MINUTES = "comfort_interval_minutes"
CONF_COMFORT_OPEN_MINUTES = "comfort_open_minutes"
CONF_COMFORT_MAX_EXCESS = "comfort_max_excess"
CONF_MANUAL_MINUTES = "manual_minutes"
CONF_FAILSAFE_MODE = "failsafe_mode"
# These two are switched off with 0.
CONF_SENSOR_TIMEOUT_HOURS = "sensor_timeout_hours"
CONF_HEATING_WARNING_HOURS = "heating_warning_hours"

FAILSAFE_CLOSED = "closed"
FAILSAFE_OPEN = "open"

DEFAULTS = {
    CONF_INVERT: False,
    CONF_INITIAL_TARGET: 21.0,
    CONF_MIN_TEMP: 5.0,
    CONF_MAX_TEMP: 30.0,
    CONF_INITIAL_HYSTERESIS: 0.3,
    CONF_OPENING_SECONDS: 180,
    CONF_CLOSING_SECONDS: 180,
    CONF_MIN_CYCLE_MINUTES: 3,
    CONF_COMFORT_INTERVAL_MINUTES: 240,
    CONF_COMFORT_OPEN_MINUTES: 20,
    CONF_COMFORT_MAX_EXCESS: 0.5,
    CONF_MANUAL_MINUTES: 30,
    CONF_FAILSAFE_MODE: FAILSAFE_CLOSED,
    CONF_SENSOR_TIMEOUT_HOURS: 6,
    CONF_HEATING_WARNING_HOURS: 48,
}

# How often control is re-evaluated and actuators are re-synchronised.
TICK = timedelta(seconds=30)
# The learned model is saved at least this often, also when the valve does not move.
SAVE_INTERVAL = timedelta(minutes=30)
# How long a missing temperature sensor is tolerated before the failsafe mode applies.
SENSOR_GRACE = timedelta(minutes=10)

# Readings outside this range (°C) are error codes, such as -127 and 85 from a
# DS18B20, and not room temperatures.
PLAUSIBLE_TEMPERATURES = (-40.0, 60.0)
# A heated room makes progress if it gets this much (°C) warmer within the warning
# time. It is close enough to the target within the same distance.
HEATING_PROGRESS = 0.5
# A sensor may cause this many evaluations at once, and then one per interval.
SENSOR_BURST = 5
SENSOR_INTERVAL = timedelta(seconds=10)
# Longest time, in ticks, between commands to an actuator that does not follow.
MAX_RETRY_TICKS = 20
# Failed commands before this is logged.
RETRIES_BEFORE_WARNING = 4

SERVICE_OPEN_VALVE = "open_valve"
SERVICE_CLOSE_VALVE = "close_valve"
SERVICE_RESUME_AUTOMATIC = "resume_automatic"
SERVICE_RESET_LEARNING = "reset_learning"
ISSUE_INSUFFICIENT_HEAT = "insufficient_heat"
ATTR_DURATION = "duration"
