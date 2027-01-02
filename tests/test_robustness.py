"""Try to make the thermostat unsafe, crash it or make it waste resources."""

from datetime import timedelta
import logging
import math
import random
from unittest.mock import patch

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import (
    EVENT_HOMEASSISTANT_FINAL_WRITE,
    EVENT_HOMEASSISTANT_STOP,
)
from homeassistant.core import CoreState
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
import pytest
from pytest_homeassistant_custom_component.common import (
    async_capture_events,
    async_mock_service,
)

from custom_components.smart_floor_heating.const import DOMAIN

from .conftest import SENSOR, VALVE
from .rooms import ROOMS, Room


@pytest.mark.parametrize("value", ["-127", "85", "1e300", "-inf", "nan", "", "on"])
async def test_impossible_temperature_is_a_sensor_fault(zone, value):
    """A disconnected DS18B20 reports -127 and must not mean full heating."""
    await zone.setup(23.0)
    await zone.set_temp(value)
    assert not zone.is_open
    await zone.advance(minutes=30)
    assert (zone.is_open, zone.reason) == (False, "sensor_fault")
    await zone.set_temp(20.0)
    await zone.advance(minutes=10)
    assert zone.is_open


async def test_frozen_sensor_does_not_heat_forever(zone, hass):
    await zone.setup(18.0)
    await zone.advance(hours=5)
    assert zone.is_open
    for _ in range(3):
        await zone.advance(minutes=30)
    await zone.advance(minutes=30)
    assert (zone.is_open, zone.reason) == (False, "sensor_fault")
    # It stays closed until the sensor reports, even if the value is the same.
    await zone.advance(hours=12)
    assert not zone.is_open
    hass.states.async_set(SENSOR, "18.0", {"unit_of_measurement": "°C"})
    await zone.advance(seconds=30)
    assert zone.is_open


@pytest.mark.parametrize(("timeout", "is_open"), [(0, True), (24, True), (3, False)])
async def test_frozen_sensor_timeout_setting(zone, timeout, is_open):
    await zone.setup(18.0, sensor_timeout_hours=timeout)
    for _ in range(20):
        await zone.advance(hours=1)
    assert zone.is_open is is_open


def warnings(hass):
    """Return the repair issues of the integration."""
    return [key for key in ir.async_get(hass).issues if key[0] == DOMAIN]


async def heat(zone, hours, temp, rise=0.0):
    """Report the temperature every hour; `rise` is in °C per hour."""
    for hour in range(hours):
        await zone.set_temp(round(temp + rise * hour, 2))
        await zone.advance(hours=1)


async def test_insufficient_heat_warning(zone, hass):
    await zone.setup(18.0, sensor_timeout_hours=0)
    await heat(zone, 47, 18.0)
    assert not warnings(hass)
    await heat(zone, 2, 18.0)
    assert len(warnings(hass)) == 1
    # It is still there after a restart, and gone when the room gets warmer.
    assert await hass.config_entries.async_reload(zone.entry.entry_id)
    await hass.async_block_till_done()
    assert len(warnings(hass)) == 1
    await zone.set_temp(18.5)
    assert not warnings(hass)


@pytest.mark.parametrize("ending", ["target", "off", "manual", "removed"])
async def test_insufficient_heat_warning_ends(zone, hass, ending):
    await zone.setup(18.0, sensor_timeout_hours=0)
    await heat(zone, 49, 18.0)
    assert len(warnings(hass)) == 1
    if ending == "target":
        await zone.call("climate", "set_temperature", temperature=18)
    elif ending == "off":
        await zone.call("climate", "turn_off")
    elif ending == "manual":
        await zone.call(DOMAIN, "close_valve")
    else:
        await hass.config_entries.async_remove(zone.entry.entry_id)
    assert not warnings(hass)


async def test_no_warning_while_slowly_getting_warmer(zone, hass):
    """A heavy house that needs weeks is not a fault."""
    await zone.setup(12.0)
    await heat(zone, 14 * 24, 12.0, rise=0.02)
    assert not warnings(hass)
    assert zone.is_open


async def test_warning_can_be_turned_off(zone, hass):
    await zone.setup(18.0, sensor_timeout_hours=0, heating_warning_hours=0)
    await heat(zone, 100, 18.0)
    assert not warnings(hass)


async def test_reporting_sensor_may_heat_for_days(zone, hass):
    """A cold spell with the same temperature reported is not a fault."""
    await zone.setup(18.0)
    for _ in range(48):
        await zone.advance(hours=1)
        hass.states.async_set(SENSOR, "18.0", {"unit_of_measurement": "°C"})
    assert (zone.is_open, zone.reason) == (True, "heat_demand")


@pytest.mark.parametrize("jump", [{"hours": 5}, {"days": 400}])
async def test_clock_set_back(zone, jump):
    """The valve must not be locked until the clock has caught up."""
    await zone.setup(18.0)
    await zone.call(DOMAIN, "open_valve", duration={"minutes": 30})
    zone.freezer.tick(-timedelta(**jump))
    controller = zone.entry.runtime_data
    controller._async_tick(dt_util.utcnow())
    for value in (
        controller._valve_changed,
        controller._hold_until - timedelta(hours=1),
        controller.override.until - timedelta(hours=1),
    ):
        assert value <= dt_util.utcnow()
    assert controller._travel.done_at <= dt_util.utcnow().timestamp() + 180


async def test_restart_with_clock_set_back(zone, hass):
    await zone.setup(18.0)
    assert await hass.config_entries.async_unload(zone.entry.entry_id)
    zone.freezer.tick(-timedelta(days=30))
    assert await hass.config_entries.async_setup(zone.entry.entry_id)
    await hass.async_block_till_done()
    controller = zone.entry.runtime_data
    assert controller._hold_until <= dt_util.utcnow() + timedelta(hours=1)


async def test_clock_set_forward_does_not_count_as_learning(zone):
    await zone.setup(21.0)
    await zone.advance(days=400)
    assert zone.state("sensor.bathroom_learning_progress").state == "0"


@pytest.mark.parametrize(
    "damage",
    [
        lambda data: data.clear(),
        lambda data: data.update(target=None),
        lambda data: data.update(hvac_mode="dry"),
        lambda data: data.update(valve_changed="yesterday"),
        lambda data: data.update(override={"is_open": True}),
        lambda data: data.update(heating_since=[1]),
        lambda data: data.update(heating_since=["2026-01-01T00:00:00+00:00"]),
        lambda data: data["control"].update(balance=None),
        lambda data: data["control"].update(balance=math.nan),
        lambda data: data["control"].update(tau=77),
        lambda data: data["control"].update(fits=[]),
        lambda data: data["control"]["fits"][3].update(xx=math.inf),
        lambda data: data["control"]["fits"][3].update(new_key=1),
    ],
)
async def test_damaged_storage(zone, hass, hass_storage, damage):
    await zone.setup(18.0)
    entry_id = zone.entry.entry_id
    assert await hass.config_entries.async_unload(entry_id)
    damage(hass_storage[f"{DOMAIN}.{entry_id}"]["data"])
    await hass.config_entries.async_setup(entry_id)
    await hass.async_block_till_done()
    assert zone.entry.state is ConfigEntryState.LOADED
    await zone.advance(hours=1)
    assert zone.is_open
    assert zone.state().state == "heat"


async def warm_up(zone, hours):
    """Heat a cold room, so slowly that the valve never moves."""
    await zone.setup(15.0)
    for minute in range(hours * 60):
        await zone.set_temp(round(15 + minute / 300, 1))
        await zone.advance(minutes=1)
    assert zone.is_open


async def test_learning_is_saved_regularly(zone, hass_storage):
    """A power cut during a long warm-up must not cost more than half an hour."""
    await warm_up(zone, 10)
    stored = hass_storage[f"{DOMAIN}.{zone.entry.entry_id}"]["data"]
    assert 9.4 < stored["control"]["observed_hours"] <= 10
    assert stored["valve_open"]


async def test_learning_is_saved_when_home_assistant_stops(zone, hass, hass_storage):
    await warm_up(zone, 4)
    await zone.advance(minutes=20)
    live = zone.entry.runtime_data.control
    hass.set_state(CoreState.stopping)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    hass.set_state(CoreState.final_write)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
    await hass.async_block_till_done()
    stored = hass_storage[f"{DOMAIN}.{zone.entry.entry_id}"]["data"]["control"]
    assert stored == live.as_dict()
    hass.set_state(CoreState.running)


async def test_steady_room_is_not_saved_too_often(zone):
    await zone.setup(23.0, comfort_interval_minutes=2880)
    store = zone.entry.runtime_data._store
    with patch.object(store, "async_delay_save") as save:
        for _ in range(24 * 60):
            await zone.advance(minutes=1)
    assert 46 <= save.call_count <= 48


async def test_unresponsive_actuator_is_not_flooded(zone, hass, caplog):
    caplog.set_level(logging.WARNING)
    hass.states.async_set("switch.dead", "off")
    await zone.setup(18.0, valves=["switch.dead"])
    calls = async_mock_service(hass, "switch", "turn_on")
    for minute in range(24 * 60):
        if minute % 60 == 0:
            await zone.set_temp(18 + (minute // 60 % 2) / 10)
        await zone.advance(minutes=1)
    # It is still retried, but slowly, and the log tells about it once.
    assert 24 < len(calls) < 400
    assert caplog.text.count("does not follow") == 1


async def test_own_switch_cannot_be_used_as_valve(zone, hass):
    await zone.setup()
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"next_step_id": "thermostat"}
    )
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"],
        {
            "name": "Loop",
            "temperature_sensor": SENSOR,
            "valves": ["switch.bathroom_floor_comfort_cycle"],
        },
    )
    assert result["errors"] == {"base": "own_entity"}


async def test_reloads_leave_nothing_behind(zone, hass):
    await zone.setup(18.0)
    await zone.advance(minutes=1)

    def usage():
        timers = [h for h in hass.loop._scheduled if not h.cancelled()]
        return len(timers), sum(hass.bus.async_listeners().values())

    before = usage()
    for _ in range(25):
        assert await hass.config_entries.async_reload(zone.entry.entry_id)
        await hass.async_block_till_done()
    after = usage()
    assert after[0] <= before[0] + 3
    assert after[1] == before[1]


async def test_chatty_sensor_does_not_flood_home_assistant(zone, hass):
    """A noisy sensor that reports every second is a common fault."""
    await zone.setup(21.0)
    ours = "bathroom"
    rng = random.Random(1)
    events = async_capture_events(hass, "state_changed")
    for _ in range(600):
        await zone.set_temp(round(21 + rng.gauss(0, 0.2), 2))
        await zone.advance(seconds=1)
    written = [event for event in events if ours in event.data["entity_id"]]
    assert len(written) < 600


async def test_state_changes_per_day(zone, hass):
    """Limit what ends up in the recorder database on a normal day."""
    room = Room(*ROOMS["standard"], air=21.0)
    await zone.setup(room.air)
    controller = zone.entry.runtime_data
    events = async_capture_events(hass, "state_changed")
    for _ in range(24 * 60):
        room.step(60, controller.valve_position / 100, 0.0)
        await zone.set_temp(round(room.air, 1))
        await zone.advance(minutes=1)
    written = [event for event in events if "bathroom" in event.data["entity_id"]]
    assert len(written) < 6000


@pytest.mark.parametrize("seed", range(4))
async def test_random_events(zone, hass, caplog, seed):
    """Whatever happens, the safety rules hold and nothing is logged as an error."""
    rng = random.Random(seed)
    await zone.setup(21.0, failsafe_mode=rng.choice(["open", "closed"]))
    controller = zone.entry.runtime_data
    values = ["unavailable", "unknown", "-127", "nan", "5", "19.5", "21", "21.4", "28"]
    actions = [
        lambda: zone.set_temp(rng.choice(values)),
        lambda: zone.advance(seconds=rng.randint(1, 90)),
        lambda: zone.advance(minutes=rng.randint(1, 600)),
        lambda: zone.call(
            "climate", "set_temperature", temperature=rng.randint(50, 300) / 10
        ),
        lambda: zone.call("climate", rng.choice(["turn_on", "turn_off"])),
        lambda: zone.call(DOMAIN, rng.choice(["open_valve", "close_valve"])),
        lambda: zone.call(
            DOMAIN, "open_valve", duration={"minutes": rng.randint(0, 90)}
        ),
        lambda: zone.call(DOMAIN, "resume_automatic"),
        lambda: zone.call(DOMAIN, "reset_learning"),
        lambda: zone.call("input_boolean", "toggle", VALVE),
        lambda: hass.config_entries.async_reload(zone.entry.entry_id),
    ]
    for _ in range(400):
        await rng.choice(actions)()
        await hass.async_block_till_done()
        controller = zone.entry.runtime_data
        reason = controller.reason
        control = controller.control
        assert controller.valve_open or reason not in ("manual_open", "heat_demand")
        if reason in ("off", "manual_close", "satisfied"):
            assert not controller.valve_open
        if controller.temperature is not None:
            assert -40 <= controller.temperature <= 60
        assert all(map(math.isfinite, (control.balance, control.gain, control._debt)))
        assert len(control._windows) < 10
    errors = [r for r in caplog.records if r.levelno >= logging.ERROR]
    assert not errors
