"""Constants for the Smart Floor Heating Thermostat integration."""

from datetime import timedelta

from homeassistant.const import Platform

DOMAIN = "smart_floor_heating"
THERMOSTAT_PLATFORMS = [
    Platform.BUTTON,
    Platform.CLIMATE,
    Platform.SENSOR,
    Platform.SWITCH,
]
SHUNT_PLATFORMS = [
    Platform.BUTTON,
    Platform.NUMBER,
    Platform.SENSOR,
    Platform.SWITCH,
]

# What a config entry controls. Entries of version 0.6 and older have no type.
CONF_TYPE = "type"
TYPE_THERMOSTAT = "thermostat"
TYPE_SHUNT = "shunt"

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
# These are switched off with 0. The last one is also used for a shunt.
CONF_SENSOR_TIMEOUT_HOURS = "sensor_timeout_hours"
CONF_HEATING_WARNING_HOURS = "heating_warning_hours"
CONF_EXERCISE_DAYS = "exercise_days"
CONF_SURPLUS = "surplus_heat"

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
    CONF_SURPLUS: False,
    CONF_EXERCISE_DAYS: 7,
}

# Configuration keys of a shunt.
CONF_WATER_SENSOR = "water_sensor"
CONF_OUTDOOR_SENSOR = "outdoor_sensor"
CONF_INDOOR_SENSOR = "indoor_sensor"
CONF_MOTOR_COVER = "motor_cover"
CONF_OPEN_RELAY = "open_relay"
CONF_CLOSE_RELAY = "close_relay"
CONF_PUMP = "pump"
CONF_THERMOSTATS = "thermostats"
CONF_HEAT_SOURCE = "heat_source"
CONF_SOURCE_WAIT_MINUTES = "source_wait_minutes"
CONF_OPEN_ROOMS = "open_rooms"
CONF_MAX_BOOST = "max_boost"
CONF_INDOOR_TARGET = "indoor_target"
CONF_CURVE_SLOPE = "curve_slope"
CONF_CURVE_BASE = "curve_base"
CONF_MIN_WATER = "min_water"
CONF_MAX_WATER = "max_water"
CONF_INDOOR_INFLUENCE = "indoor_influence"
CONF_OUTDOOR_HOURS = "outdoor_hours"
CONF_HEATING_LIMIT = "heating_limit"
CONF_RUNNING_SECONDS = "running_seconds"
CONF_SETTLE_SECONDS = "settle_seconds"
CONF_DEADBAND = "deadband"
CONF_WATER_FAILSAFE = "water_failsafe"
CONF_SHELLY_SCRIPT = "shelly_script"
FAILSAFE_HOLD = "hold"

SHUNT_DEFAULTS = {
    CONF_OPEN_ROOMS: True,
    CONF_MAX_BOOST: 2.0,
    CONF_INDOOR_TARGET: 21.0,
    CONF_CURVE_SLOPE: 0.5,
    CONF_CURVE_BASE: 25.0,
    CONF_MIN_WATER: 20.0,
    CONF_MAX_WATER: 40.0,
    CONF_INDOOR_INFLUENCE: 50,
    CONF_OUTDOOR_HOURS: 2.0,
    CONF_HEATING_LIMIT: 17.0,
    CONF_RUNNING_SECONDS: 120,
    CONF_SETTLE_SECONDS: 60,
    CONF_DEADBAND: 0.5,
    CONF_SOURCE_WAIT_MINUTES: 3,
    CONF_WATER_FAILSAFE: FAILSAFE_CLOSED,
    CONF_SHELLY_SCRIPT: False,
    CONF_EXERCISE_DAYS: 7,
}

# A room gives away heat when it is this much (°C) above its target, and stops closer
# to the target, so that it never gets too cold.
SURPLUS_START = 1.0
SURPLUS_STOP = 0.5
# The circulating water may be this much (°C) warmer than the room. Warmer water would
# heat the room instead. The second value applies once the room gives away heat.
SURPLUS_WATER_START = 2.0
SURPLUS_WATER_STOP = 3.0
# What a shunt has told its thermostats is forgotten after this time.
SUPPLY_VALID = timedelta(minutes=5)

# A valve or pump that is exercised stays in the other position this long.
EXERCISE_TIME = timedelta(minutes=1)

# How often the shunt control is evaluated.
SHUNT_TICK = timedelta(seconds=10)
# How often control is re-evaluated and actuators are re-synchronised.
TICK = timedelta(seconds=30)
# The learned model is saved at least this often, also when the valve does not move.
SAVE_INTERVAL = timedelta(minutes=30)
# How long a missing temperature sensor is tolerated before the failsafe mode applies.
# Short losses of contact are common, and a floor is so slow that they do not matter.
SENSOR_GRACE = timedelta(minutes=30)

# Readings outside this range (°C) are error codes, such as -127 and 85 from a
# DS18B20, and not room temperatures.
PLAUSIBLE_TEMPERATURES = (-40.0, 60.0)
# The same for water. 85 may be an error code, but can also be real.
PLAUSIBLE_WATER = (0.0, 110.0)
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
ISSUE_MOTOR = "motor_not_stopping"
ISSUE_OVERHEATED = "water_overheated"
ISSUE_SCRIPT = "failsafe_script"
ATTR_DURATION = "duration"
