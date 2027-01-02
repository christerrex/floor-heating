"""Tests of the thermostat in Home Assistant."""

from homeassistant.helpers import device_registry as dr, entity_registry as er
from homeassistant.util.unit_system import US_CUSTOMARY_SYSTEM
from pytest_homeassistant_custom_component.common import async_mock_service

from custom_components.smart_floor_heating.const import DOMAIN
from custom_components.smart_floor_heating.controller import get_store

from .conftest import CLIMATE, SENSOR, VALVE

COMFORT = "switch.bathroom_floor_comfort_cycle"
NO_COMFORT = {"comfort_interval_minutes": 2880}


async def test_hysteresis_and_minimum_cycle(zone):
    await zone.setup(21.0, min_cycle_minutes=10, **NO_COMFORT)
    assert not zone.is_open
    assert zone.reason == "satisfied"
    await zone.advance(hours=1)
    await zone.set_temp(20.8)
    assert not zone.is_open
    await zone.set_temp(20.7)
    assert zone.is_open
    assert zone.state().attributes["hvac_action"] == "heating"

    # Warm enough, but opening time + minimum cycle (13 min) has not passed.
    await zone.set_temp(21.3)
    await zone.advance(minutes=12)
    assert zone.is_open
    await zone.advance(minutes=1)
    assert not zone.is_open
    assert zone.state().attributes["hvac_action"] == "idle"


async def test_target_change_acts_at_once(zone):
    await zone.setup(20.0)
    assert zone.is_open
    await zone.call("climate", "set_temperature", temperature=18)
    assert not zone.is_open
    await zone.call("climate", "set_temperature", temperature=22)
    assert zone.is_open


async def test_off(zone):
    await zone.setup(18.0)
    await zone.call("climate", "turn_off")
    assert (zone.is_open, zone.state().state) == (False, "off")
    assert zone.state().attributes["hvac_action"] == "off"
    await zone.advance(hours=10)
    assert not zone.is_open
    await zone.call("climate", "turn_on")
    assert zone.is_open


async def test_valve_travel_sensors(zone):
    await zone.setup(20.0, opening_seconds=200)
    state, position = "sensor.bathroom_valve_state", "sensor.bathroom_valve_position"
    assert zone.state(state).state == "opening"
    await zone.advance(seconds=100)
    assert zone.state(position).state == "50"
    await zone.advance(seconds=100)
    assert (zone.state(state).state, zone.state(position).state) == ("open", "100")


async def test_comfort_cycle(zone):
    await zone.setup(21.5)
    await zone.advance(minutes=239)
    assert not zone.is_open
    await zone.advance(minutes=1)
    assert zone.is_open
    assert zone.reason == "comfort_cycle"
    # 3 min opening time + 20 min fully open.
    await zone.advance(minutes=22)
    assert zone.is_open
    await zone.advance(minutes=1)
    assert not zone.is_open
    # The next cycle comes a full interval later.
    await zone.advance(minutes=239)
    assert not zone.is_open
    await zone.advance(minutes=1)
    assert zone.is_open


async def test_comfort_cycle_respects_excess_temperature(zone):
    await zone.setup(21.6)
    await zone.advance(hours=5)
    assert not zone.is_open
    await zone.set_temp(21.5)
    assert zone.reason == "comfort_cycle"
    await zone.set_temp(21.6)
    assert not zone.is_open


async def test_comfort_cycle_switch(zone):
    await zone.setup(21.5)
    await zone.call("switch", "turn_off", COMFORT)
    await zone.advance(hours=9)
    assert not zone.is_open
    await zone.call("switch", "turn_on", COMFORT)
    assert zone.is_open
    await zone.call("switch", "turn_off", COMFORT)
    assert not zone.is_open


async def test_comfort_cycle_continues_as_heat_demand(zone):
    await zone.setup(21.0)
    await zone.advance(hours=4)
    assert zone.reason == "comfort_cycle"
    await zone.set_temp(20.6)
    assert zone.reason == "heat_demand"
    await zone.advance(hours=1)
    assert zone.is_open


async def test_open_and_close_with_duration(zone):
    await zone.setup(23.0)
    await zone.call(DOMAIN, "open_valve", duration={"minutes": 10})
    assert zone.is_open
    assert zone.reason == "manual_open"
    await zone.advance(minutes=12)
    assert zone.is_open
    await zone.advance(minutes=1)
    assert not zone.is_open

    await zone.set_temp(18.0)
    await zone.advance(minutes=30)
    assert zone.is_open
    await zone.call(DOMAIN, "close_valve", duration={"minutes": 60})
    assert (zone.is_open, zone.reason) == (False, "manual_close")
    await zone.advance(minutes=63)
    assert zone.is_open


async def test_open_until_resumed(zone):
    await zone.setup(23.0)
    await zone.call(DOMAIN, "open_valve")
    await zone.advance(days=2)
    assert zone.is_open
    await zone.call(DOMAIN, "resume_automatic")
    assert not zone.is_open


async def test_buttons(zone):
    await zone.setup(23.0)
    await zone.call("button", "press", "button.bathroom_open_valve")
    assert zone.is_open
    await zone.call("button", "press", "button.bathroom_close_valve")
    assert (zone.is_open, zone.reason) == (False, "manual_close")
    await zone.call("button", "press", "button.bathroom_resume_automatic_control")
    assert zone.reason == "satisfied"


async def test_sensor_failure(zone, hass):
    await zone.setup(20.0)
    await zone.set_temp("unavailable")
    await zone.advance(minutes=29)
    assert zone.is_open
    await zone.advance(minutes=1)
    assert (zone.is_open, zone.reason) == (False, "sensor_fault")
    assert zone.state().attributes["current_temperature"] is None
    await zone.set_temp("nan")
    assert zone.reason == "sensor_fault"
    await zone.advance(minutes=20)
    await zone.set_temp(20.0)
    assert zone.is_open


async def test_failsafe_open(zone):
    await zone.setup(23.0, failsafe_mode="open")
    await zone.set_temp("unavailable")
    await zone.advance(minutes=29)
    assert not zone.is_open
    await zone.advance(minutes=1)
    assert (zone.is_open, zone.reason) == (True, "sensor_fault")
    await zone.advance(hours=5)
    assert zone.is_open

    # Off and manual control still come first.
    await zone.call("climate", "turn_off")
    assert (zone.is_open, zone.reason) == (False, "off")
    await zone.call("climate", "turn_on")
    assert zone.is_open
    await zone.call(DOMAIN, "close_valve")
    assert not zone.is_open
    await zone.call(DOMAIN, "resume_automatic")
    assert zone.is_open

    # A warm room closes the valve as soon as the sensor is back.
    await zone.set_temp(23.0)
    assert (zone.is_open, zone.reason) == (False, "satisfied")


async def test_failsafe_open_when_sensor_never_appears(zone):
    await zone.setup(None, failsafe_mode="open")
    assert (zone.is_open, zone.reason) == (False, "waiting_for_sensor")
    await zone.advance(minutes=30)
    assert (zone.is_open, zone.reason) == (True, "sensor_fault")


async def test_failsafe_defaults_to_closed_for_existing_entries(zone, hass):
    await zone.setup(20.0)
    options = dict(zone.entry.options)
    del options["failsafe_mode"]
    hass.config_entries.async_update_entry(zone.entry, options=options)
    assert await hass.config_entries.async_reload(zone.entry.entry_id)
    await zone.set_temp("unavailable")
    await zone.advance(minutes=30)
    assert (zone.is_open, zone.reason) == (False, "sensor_fault")


async def test_exercise_in_summer(zone):
    """A valve that is never used would seize, also when the thermostat is off."""
    await zone.setup(25.0)
    await zone.call("climate", "turn_off")
    await zone.advance(days=6, hours=23)
    assert not zone.is_open
    await zone.advance(hours=1)
    assert (zone.is_open, zone.reason) == (True, "exercise")
    # 3 min opening time and 1 min open.
    await zone.advance(minutes=3, seconds=50)
    assert zone.is_open
    await zone.advance(seconds=10)
    assert (zone.is_open, zone.reason) == (False, "off")
    await zone.advance(days=6)
    assert not zone.is_open
    await zone.advance(days=1)
    assert zone.is_open


async def test_exercise_of_an_open_valve(zone):
    await zone.setup(15.0, sensor_timeout_hours=0)
    await zone.advance(days=7)
    assert (zone.is_open, zone.reason) == (False, "exercise")
    await zone.advance(minutes=4)
    assert (zone.is_open, zone.reason) == (True, "heat_demand")


async def test_exercise_does_not_disturb_manual_control(zone):
    await zone.setup(25.0)
    await zone.call(DOMAIN, "close_valve")
    await zone.advance(days=20)
    assert (zone.is_open, zone.reason) == (False, "manual_close")
    await zone.call(DOMAIN, "resume_automatic")
    assert zone.reason == "exercise"
    await zone.call(DOMAIN, "close_valve")
    assert not zone.is_open


async def test_exercise_is_remembered_over_a_restart(zone, hass):
    await zone.setup(25.0)
    await zone.call("climate", "turn_off")
    await zone.advance(days=5)
    assert await hass.config_entries.async_reload(zone.entry.entry_id)
    await zone.advance(days=2)
    assert zone.reason == "exercise"


async def test_exercise_can_be_turned_off(zone):
    await zone.setup(25.0, exercise_days=0)
    await zone.call("climate", "turn_off")
    await zone.advance(days=60)
    assert (zone.is_open, zone.reason) == (False, "off")


async def test_actuator_is_kept_in_sync(zone, hass):
    await zone.setup(20.0, valves=[VALVE, "input_boolean.valve_2"])
    assert zone.state("input_boolean.valve_2").state == "on"
    await zone.call("input_boolean", "turn_off", VALVE)
    assert not zone.is_open
    await zone.advance(seconds=30)
    assert zone.is_open


async def test_inverted_actuator(zone):
    await zone.setup(20.0, invert=True)
    assert zone.state().attributes["hvac_action"] == "heating"
    assert zone.state(VALVE).state == "off"
    await zone.call("climate", "turn_off")
    assert zone.state(VALVE).state == "on"


async def test_valve_entity(zone, hass):
    calls = async_mock_service(hass, "valve", "open_valve")
    hass.states.async_set("valve.floor", "closed")
    await zone.setup(20.0, valves=["valve.floor"])
    assert calls[0].data["entity_id"] in ("valve.floor", ["valve.floor"])


async def test_unavailable_actuator_is_commanded_when_back(zone, hass):
    hass.states.async_set("switch.floor", "unavailable")
    await zone.setup(20.0, valves=["switch.floor"])
    # Loading our own switches registers the real action, so mock it afterwards.
    calls = async_mock_service(hass, "switch", "turn_on")
    await zone.advance(minutes=5)
    assert not calls
    hass.states.async_set("switch.floor", "off")
    await zone.advance(seconds=30)
    assert len(calls) == 1


async def test_takes_over_from_hysteresis_and_reset(zone):
    await zone.setup(21.0, **NO_COMFORT)
    assert zone.state().attributes["control_method"] == "hysteresis"
    assert zone.state("sensor.bathroom_requested_opening").state == "unknown"
    for _ in range(12 * 4 + 1):
        await zone.advance(minutes=15)
    assert zone.state("sensor.bathroom_learning_progress").state == "100"
    assert zone.state().attributes["control_method"] == "predictive"
    assert zone.state("sensor.bathroom_requested_opening").state != "unknown"

    switch = "switch.bathroom_predictive_control"
    await zone.call("switch", "turn_off", switch)
    assert zone.state().attributes["control_method"] == "hysteresis"
    await zone.call("switch", "turn_on", switch)
    assert zone.state().attributes["control_method"] == "predictive"
    await zone.call(DOMAIN, "reset_learning")
    assert zone.state("sensor.bathroom_learning_progress").state == "0"


async def test_learning_pauses_in_a_room_that_is_too_warm(zone):
    await zone.setup(23.0, **NO_COMFORT)
    progress = "sensor.bathroom_learning_progress"
    for _ in range(16):
        await zone.advance(minutes=15)
    assert zone.state(progress).state == "0"
    await zone.set_temp(21.0)
    for _ in range(24):
        await zone.advance(minutes=15)
    assert int(zone.state(progress).state) > 15


async def test_upgrade_from_first_version(zone, hass, hass_storage):
    """Settings are kept, the old model is dropped and old sensors are removed."""
    await zone.setup(20.0)
    entry_id = zone.entry.entry_id
    assert await hass.config_entries.async_unload(entry_id)
    data = hass_storage[f"{DOMAIN}.{entry_id}"]["data"]
    del data["control"]
    data["model"] = {"heating_rate": 0.5}
    data["target"] = 22.5
    registry = er.async_get(hass)
    old = registry.async_get_or_create(
        "sensor", DOMAIN, f"{entry_id}_overshoot", config_entry=zone.entry
    )
    assert await hass.config_entries.async_setup(entry_id)
    await hass.async_block_till_done()
    assert zone.state().attributes["temperature"] == 22.5
    assert registry.async_get(old.entity_id) is None


async def test_state_survives_reload(zone, hass):
    await zone.setup(20.0)
    await zone.call("climate", "set_temperature", temperature=22.5)
    await zone.call("switch", "turn_off", COMFORT)
    await zone.call(DOMAIN, "close_valve", duration={"hours": 2})
    zone.entry.runtime_data.control.balance = 0.42

    assert await hass.config_entries.async_unload(zone.entry.entry_id)
    hass.states.async_set(SENSOR, "unavailable")
    assert await hass.config_entries.async_setup(zone.entry.entry_id)
    await hass.async_block_till_done()
    assert zone.state().attributes["temperature"] == 22.5
    assert zone.state(COMFORT).state == "off"
    assert zone.reason == "manual_close"
    assert zone.state("sensor.bathroom_balance_opening").state == "42"


async def test_restart_without_sensor_keeps_heating(zone, hass):
    await zone.setup(20.0)
    assert await hass.config_entries.async_unload(zone.entry.entry_id)
    hass.states.async_remove(SENSOR)
    assert await hass.config_entries.async_setup(zone.entry.entry_id)
    await hass.async_block_till_done()
    assert (zone.is_open, zone.reason) == (True, "waiting_for_sensor")
    await zone.set_temp(20.0)
    assert (zone.is_open, zone.reason) == (True, "heat_demand")


async def test_remove_closes_valve_and_clears_storage(zone, hass, hass_storage):
    await zone.setup(20.0)
    entry_id = zone.entry.entry_id
    assert await hass.config_entries.async_remove(entry_id)
    await hass.async_block_till_done()
    assert not zone.is_open
    assert zone.state() is None
    assert await get_store(hass, entry_id).async_load() is None


async def test_fahrenheit(zone, hass):
    hass.config.units = US_CUSTOMARY_SYSTEM
    await zone.set_temp(68, unit="°F")
    await zone.setup(None)
    assert zone.is_open
    assert zone.state().attributes["current_temperature"] == 68
    await zone.call("climate", "set_temperature", temperature=66)
    assert not zone.is_open


async def test_entities_share_one_device(zone, hass):
    await zone.setup()
    registry = er.async_get(hass)
    entities = er.async_entries_for_config_entry(registry, zone.entry.entry_id)
    assert len(entities) == 17
    assert registry.async_get(CLIMATE)
    devices = dr.async_entries_for_config_entry(dr.async_get(hass), zone.entry.entry_id)
    assert [device.name for device in devices] == ["Bathroom"]
