"""Tests of the mixing valve in Home Assistant, with a simulated motor."""

from datetime import timedelta
import random
from unittest.mock import PropertyMock, patch

from homeassistant.config_entries import SOURCE_USER, ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.smart_floor_heating.const import DOMAIN, SHUNT_DEFAULTS
from custom_components.smart_floor_heating.controller import FloorHeatingController

from .conftest import CLIMATE, Zone
from .plants import Shunt

OPEN, CLOSE = "input_boolean.shunt_open", "input_boolean.shunt_close"
PUMP = "input_boolean.pump"
WATER, OUTDOOR, INDOOR = "sensor.supply", "sensor.outdoor", "sensor.indoor"
ROOM = "climate.hall"
CELSIUS = {"unit_of_measurement": "°C"}


class Plant:
    """A shunt in Home Assistant together with its simulated pipes."""

    def __init__(self, hass, freezer):
        self.hass = hass
        self.freezer = freezer
        self.shunt = Shunt(position=0.0)
        self.entry = None
        self.flow = True
        self.report = True

    async def setup(self, outdoor=0.0, **options):
        """Set up the shunt; the curve gives 36.5 °C at 0 °C outdoors."""
        self.set(OUTDOOR, outdoor)
        self.set(WATER, self.shunt.measured)
        self.entry = MockConfigEntry(
            domain=DOMAIN,
            title="Floor",
            options={
                **SHUNT_DEFAULTS,
                "type": "shunt",
                "name": "Floor",
                "water_sensor": WATER,
                "outdoor_sensor": OUTDOOR,
                "open_relay": OPEN,
                "close_relay": CLOSE,
                **options,
            },
        )
        self.entry.add_to_hass(self.hass)
        assert await self.hass.config_entries.async_setup(self.entry.entry_id)
        await self.hass.async_block_till_done()
        assert self.entry.state is ConfigEntryState.LOADED

    @property
    def controller(self):
        return self.entry.runtime_data

    def set(self, entity_id, value, **attributes):
        self.hass.states.async_set(entity_id, str(value), {**CELSIUS, **attributes})

    def is_on(self, entity_id):
        return self.hass.states.get(entity_id).state == "on"

    def state(self, name):
        return self.hass.states.get(f"sensor.floor_{name}").state

    @property
    def status(self):
        return self.state("mixing_valve_status")

    async def run(self, seconds):
        """Advance second by second and move the valve as the relays say."""
        for _ in range(seconds):
            opening, closing = self.is_on(OPEN), self.is_on(CLOSE)
            assert not (opening and closing), "Both relays are on"
            self.shunt.step(opening - closing, self.flow)
            if self.report:
                self.set(WATER, self.shunt.measured)
            self.freezer.tick(timedelta(seconds=1))
            async_fire_time_changed(self.hass)
            await self.hass.async_block_till_done()

    async def call(self, domain, service, entity_id, **data):
        await self.hass.services.async_call(
            domain, service, {"entity_id": entity_id, **data}, blocking=True
        )
        await self.hass.async_block_till_done()

    def issues(self):
        return {key[1].split(f"_{self.entry.entry_id}")[0] for key in self._issues()}

    def _issues(self):
        return [key for key in ir.async_get(self.hass).issues if key[0] == DOMAIN]


@pytest.fixture
async def plant(hass, freezer):
    names = ("shunt_open", "shunt_close", "pump")
    assert await async_setup_component(
        hass, "input_boolean", {"input_boolean": {name: {} for name in names}}
    )
    return Plant(hass, freezer)


async def test_regulates_to_the_curve(plant):
    plant.shunt.position = 0.6
    await plant.setup()
    assert plant.status == "calibrating"
    await plant.run(1500)
    assert plant.status == "regulating"
    assert plant.state("target_water_temperature") == "36.5"
    assert abs(plant.shunt.water - 36.5) < 1
    position = float(plant.state("mixing_valve_position")) / 100
    assert abs(position - plant.shunt.position) < 0.03


async def test_curve_can_be_changed_in_the_user_interface(plant):
    await plant.setup(indoor_sensor=INDOOR)
    plant.set(INDOOR, 20.0)
    await plant.run(10)
    # 1 °C too cold at 50 % gives 2.5 °C: 36.5 + 2.5.
    assert plant.state("target_water_temperature") == "39.0"
    assert plant.state("indoor_correction") == "2.5"
    plant.set(INDOOR, "unavailable")
    await plant.run(10)
    assert plant.state("target_water_temperature") == "36.5"

    number = "number.floor_desired_indoor_temperature"
    await plant.call("number", "set_value", number, value=20)
    assert plant.state("target_water_temperature") == "35.0"
    await plant.call("number", "set_value", "number.floor_curve_slope", value=0.3)
    assert plant.state("target_water_temperature") == "31.0"
    assert plant.entry.options["curve_slope"] == 0.3
    assert plant.entry.options["indoor_target"] == 20


async def test_outdoor_temperature_is_averaged_and_remembered(plant):
    await plant.setup(outdoor=10.0)
    plant.set(OUTDOOR, 0.0)
    await plant.run(1200)
    average = float(plant.state("average_outdoor_temperature"))
    assert 8 < average < 9
    plant.set(OUTDOOR, "unavailable")
    await plant.run(600)
    assert float(plant.state("average_outdoor_temperature")) == average


async def test_off_closes_the_valve(plant):
    await plant.setup()
    await plant.run(900)
    assert plant.shunt.position > 0.1
    await plant.call("switch", "turn_off", "switch.floor_heating")
    await plant.run(200)
    assert (plant.status, plant.shunt.position) == ("off", 0)
    assert plant.controller.control.closed


async def test_summer(plant):
    await plant.setup(outdoor=20.0, pump=PUMP)
    await plant.run(200)
    assert plant.status == "no_heating_needed"
    assert (plant.shunt.position, plant.is_on(PUMP)) == (0, False)


async def test_cool_summer_night_is_still_summer(plant, hass):
    """The curve follows the night, but the season does not."""
    await plant.setup(outdoor=20.0)

    async def hours(count, temperature):
        plant.set(OUTDOOR, temperature)
        for _ in range(count * 60):
            plant.freezer.tick(timedelta(minutes=1))
            async_fire_time_changed(hass)
            await hass.async_block_till_done()

    for _ in range(3):
        await hours(8, 12.0)
        assert float(plant.state("average_outdoor_temperature")) < 12.5
        assert plant.status == "no_heating_needed"
        await hours(16, 23.0)
    day = float(plant.state("outdoor_temperature_24_h_average"))
    assert 17 < day < 22

    # Between the limits, the season is remembered over a restart.
    await hours(24, 14.5)
    assert 16 < float(plant.state("outdoor_temperature_24_h_average")) < 17
    assert plant.status == "no_heating_needed"
    assert await hass.config_entries.async_reload(plant.entry.entry_id)
    await hours(1, 16.5)
    assert plant.status == "no_heating_needed"
    await hours(48, 8.0)
    assert plant.status != "no_heating_needed"


async def skip(plant, **delta):
    """Let days pass without moving anything."""
    plant.freezer.tick(timedelta(**delta))
    async_fire_time_changed(plant.hass)
    await plant.hass.async_block_till_done()


async def test_exercise_in_summer(plant, hass):
    """The pump and the valve run once a week, and never together."""
    await plant.setup(outdoor=25.0, pump=PUMP)
    await plant.run(200)
    assert plant.status == "no_heating_needed"
    await skip(plant, days=6, hours=23)
    await plant.run(30)
    assert not plant.is_on(PUMP)
    # A restart does not start the week over.
    assert await hass.config_entries.async_reload(plant.entry.entry_id)
    await skip(plant, hours=1)
    pump = opening = highest = 0
    for _ in range(600):
        await plant.run(1)
        pump += plant.is_on(PUMP)
        opening += plant.is_on(OPEN)
        highest = max(highest, plant.shunt.position)
        assert not (plant.is_on(PUMP) and plant.is_on(OPEN))
    assert 50 <= pump <= 80
    assert 20 <= opening <= 30
    assert 0.15 < highest < 0.25
    assert plant.shunt.position == 0
    assert plant.status == "no_heating_needed"
    # Once is enough.
    await skip(plant, days=6)
    await plant.run(60)
    assert not plant.is_on(PUMP) and not plant.is_on(OPEN)


async def test_no_exercise_with_hot_water_or_when_turned_off(plant):
    await plant.setup(outdoor=25.0, pump=PUMP)
    plant.shunt.returned = plant.shunt.water = 50.0
    await plant.run(200)
    await skip(plant, days=8)
    await plant.run(120)
    assert not plant.is_on(PUMP)
    assert plant.shunt.position == 0


async def test_exercise_of_the_shunt_can_be_turned_off(plant):
    await plant.setup(outdoor=25.0, pump=PUMP, exercise_days=0)
    await plant.run(200)
    await skip(plant, days=60)
    await plant.run(120)
    assert not plant.is_on(PUMP)
    assert plant.shunt.position == 0


async def test_waits_for_flow(plant):
    """Without flow the sensor cools down, and must not make the valve open."""
    plant.set(ROOM, "heat", hvac_action="idle")
    await plant.setup(thermostats=[ROOM], pump=PUMP, open_rooms=False)
    plant.flow = False
    await plant.run(600)
    assert (plant.status, plant.shunt.position) == ("waiting_for_flow", 0)
    assert not plant.is_on(PUMP)

    plant.set(ROOM, "heat", hvac_action="heating")
    plant.flow = True
    await plant.run(100)
    assert plant.is_on(PUMP)
    assert plant.status == "waiting_for_flow"
    await plant.run(900)
    assert plant.status == "regulating"
    assert abs(plant.shunt.water - 36.5) < 1.5

    # The position is kept until there is heat demand again.
    position = plant.shunt.position
    plant.set(ROOM, "heat", hvac_action="idle")
    plant.flow = False
    await plant.run(1200)
    assert plant.shunt.position == pytest.approx(position, abs=0.25)
    assert not plant.is_on(PUMP)


async def test_rooms_without_thermostat_always_get_heat(plant):
    """An idle thermostat must neither stop the pump nor the regulation."""
    plant.set(ROOM, "heat", hvac_action="idle")
    await plant.setup(thermostats=[ROOM], pump=PUMP)
    await plant.run(1500)
    assert plant.is_on(PUMP)
    assert plant.status == "regulating"
    assert abs(plant.shunt.water - 36.5) < 1
    plant.set(OUTDOOR, 20)
    plant.controller._outdoor_hours = plant.controller._season_hours = 0
    await plant.run(200)
    assert not plant.is_on(PUMP)


async def test_thermostats_only_raise_the_temperature(plant, hass, freezer):
    zone = Zone(hass, freezer)
    hass.states.async_set("input_boolean.valve", "off")
    await zone.setup(21.0)
    await plant.setup(thermostats=[CLIMATE], outdoor=10.0)
    curve = 31.5

    async def target_with(opening, hours=5):
        with patch.object(
            FloorHeatingController,
            "requested_opening",
            PropertyMock(return_value=opening),
        ):
            for _ in range(hours * 60):
                freezer.tick(timedelta(minutes=1))
                async_fire_time_changed(hass)
                await hass.async_block_till_done()
            return float(plant.state("target_water_temperature"))

    assert await target_with(None) == curve
    assert await target_with(0.0) == curve
    assert await target_with(0.8) == curve
    assert await target_with(0.9) == pytest.approx(curve + 1, abs=0.1)
    assert await target_with(1.0) == pytest.approx(curve + 2, abs=0.1)
    assert plant.state("boost_from_thermostats") == "2.0"
    # Not in summer, when no water is heated.
    plant.controller._season_hours = 2
    plant.set(OUTDOOR, 30.0)
    assert await target_with(1.0, hours=12) == 21.5
    assert plant.state("boost_from_thermostats") == "0.0"
    plant.set(OUTDOOR, 10.0)
    assert await target_with(1.0, hours=24) == pytest.approx(curve + 2, abs=0.1)
    # It goes away slowly, and not below the curve.
    assert curve < await target_with(0.0, hours=1) < curve + 1
    assert await target_with(0.0) == curve


async def test_indoor_sensor_can_lower_the_temperature(plant):
    await plant.setup(indoor_sensor=INDOOR, indoor_influence=100)
    plant.set(INDOOR, 21.6)
    await plant.run(10)
    assert plant.state("target_water_temperature") == "33.5"


async def test_too_hot_closes_and_stops_the_pump(plant):
    await plant.setup(pump=PUMP)
    await plant.run(900)
    plant.shunt.hot = 95
    plant.shunt.water = 60
    await plant.run(20)
    assert plant.status == "too_hot"
    assert not plant.is_on(PUMP)
    await plant.run(300)
    assert plant.shunt.water < 42
    assert plant.status != "too_hot"
    assert plant.is_on(PUMP)
    assert not plant.issues()


async def test_closed_but_still_too_hot_is_reported(plant):
    """For example when the relays are swapped, or the valve leaks."""
    await plant.setup()
    plant.shunt.returned = plant.shunt.water = 50.0
    await plant.run(900)
    assert plant.status == "too_hot"
    assert plant.issues() == {"water_overheated"}
    plant.shunt.returned = plant.shunt.water = 30.0
    await plant.run(30)
    assert not plant.issues()


@pytest.mark.parametrize(("mode", "closes"), [("closed", True), ("hold", False)])
async def test_supply_sensor_failure(plant, mode, closes):
    await plant.setup(water_failsafe=mode)
    await plant.run(900)
    position = plant.shunt.position
    assert position > 0.1
    plant.report = False
    plant.set(WATER, "unavailable")
    await plant.run(110)
    assert plant.shunt.position == pytest.approx(position, abs=0.01)
    await plant.run(200)
    assert plant.status == "sensor_fault"
    expected = 0 if closes else position
    assert plant.shunt.position == pytest.approx(expected, abs=0.01)
    plant.report = True
    await plant.run(900)
    assert plant.status == "regulating"


async def test_frozen_supply_sensor(plant):
    """A sensor that stops at a low value must not open the valve completely."""
    plant.report = False
    await plant.setup()
    highest = 0
    for _ in range(40):
        await plant.run(60)
        highest = max(highest, plant.shunt.position)
    assert highest < 0.85
    assert plant.status == "sensor_fault"
    assert plant.shunt.position == 0


async def test_motor_is_stopped_with_home_assistant(plant, hass):
    await plant.setup()
    await plant.run(15)
    assert plant.is_on(CLOSE)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    assert not plant.is_on(CLOSE)
    await plant.run(60)
    assert not plant.is_on(CLOSE) and not plant.is_on(OPEN)


async def test_position_is_kept_over_an_orderly_restart_only(plant, hass, hass_storage):
    await plant.setup()
    await plant.run(900)
    position = plant.controller.control.position
    entry_id = plant.entry.entry_id
    assert await hass.config_entries.async_unload(entry_id)
    assert not plant.is_on(OPEN) and not plant.is_on(CLOSE)
    assert await hass.config_entries.async_setup(entry_id)
    await hass.async_block_till_done()
    assert plant.controller.control.calibrated
    assert plant.controller.control.position == position

    # A crash in the middle of a movement: the position is found again.
    stored = hass_storage[f"{DOMAIN}.{entry_id}"]["data"]
    assert stored["clean"] is False
    crashed = {**stored}
    assert await hass.config_entries.async_unload(entry_id)
    hass_storage[f"{DOMAIN}.{entry_id}"]["data"] = crashed
    await plant.call("input_boolean", "turn_on", OPEN)
    assert await hass.config_entries.async_setup(entry_id)
    await hass.async_block_till_done()
    assert not plant.is_on(OPEN)
    assert plant.status == "calibrating"


@pytest.mark.parametrize(
    "damage",
    [
        lambda data: data.clear(),
        lambda data: data.update(outdoor="cold"),
        lambda data: data.update(control=None),
        lambda data: data["control"].update(gain=None),
    ],
)
async def test_damaged_storage(plant, hass, hass_storage, damage):
    await plant.setup()
    entry_id = plant.entry.entry_id
    assert await hass.config_entries.async_unload(entry_id)
    damage(hass_storage[f"{DOMAIN}.{entry_id}"]["data"])
    assert await hass.config_entries.async_setup(entry_id)
    await plant.run(900)
    assert plant.status == "regulating"


async def test_relay_turned_on_by_someone_else_is_stopped(plant):
    await plant.setup()
    await plant.run(1200)
    assert plant.status == "regulating"
    await plant.call("input_boolean", "turn_on", OPEN)
    await plant.run(25)
    assert plant.status == "calibrating"
    await plant.run(900)
    assert plant.status == "regulating"
    assert not plant.issues()


async def test_unavailable_relays_are_reported(plant, hass):
    relays = ("switch.open", "switch.close")
    for relay in relays:
        hass.states.async_set(relay, "off")
    await plant.setup(open_relay=relays[0], close_relay=relays[1])
    calls = async_mock_service(hass, "switch", "turn_off")
    async_mock_service(hass, "switch", "turn_on")
    await plant.run(300)
    assert plant.status == "regulating"
    for relay in relays:
        hass.states.async_set(relay, "unavailable")
    calls.clear()
    await plant.run(600)
    assert plant.status == "motor_fault"
    assert plant.issues() == {"motor_not_stopping"}
    assert len(calls) <= 130
    for relay in relays:
        hass.states.async_set(relay, "off")
    await plant.run(60)
    assert not plant.issues()
    assert plant.status == "calibrating"


async def test_cover(plant, hass):
    """A Shelly in cover mode."""
    hass.states.async_set("cover.shunt", "open")
    calls = {
        name: async_mock_service(hass, "cover", name)
        for name in ("open_cover", "close_cover", "stop_cover")
    }
    await plant.setup(open_relay=None, close_relay=None, motor_cover="cover.shunt")
    await plant.run(180)
    # 132 seconds in pulses of at most 30.
    assert len(calls["close_cover"]) == 5
    assert len(calls["stop_cover"]) == 6
    assert plant.controller.control.calibrated
    await plant.run(60)
    assert calls["open_cover"]


async def test_reload_while_moving_leaves_nothing_behind(plant, hass):
    await plant.setup()
    listeners = sum(hass.bus.async_listeners().values())
    for _ in range(15):
        await plant.run(13)
        assert plant.is_on(CLOSE)
        assert await hass.config_entries.async_reload(plant.entry.entry_id)
        await hass.async_block_till_done()
    assert sum(hass.bus.async_listeners().values()) <= listeners


@pytest.mark.parametrize("seed", range(4))
async def test_random_events(plant, hass, caplog, seed):
    """Whatever happens: never both relays, and no pulse longer than allowed."""
    rng = random.Random(seed)
    plant.set(ROOM, "heat", hvac_action="heating")
    await plant.setup(thermostats=[ROOM], pump=PUMP, indoor_sensor=INDOOR)

    async def water(value):
        plant.report = value is None
        if value is not None:
            plant.set(WATER, value)

    async def hot():
        plant.shunt.hot = rng.choice([30, 45, 60, 80])

    async def room():
        plant.set(ROOM, "heat", hvac_action=rng.choice(["heating", "idle"]))

    async def switch():
        service = rng.choice(["turn_on", "turn_on", "turn_off"])
        await plant.call("switch", service, "switch.floor_heating")

    async def outdoor():
        plant.set(OUTDOOR, rng.choice([-25, 0, 10, 25, "unknown", -127]))

    actions = [
        lambda: water(rng.choice([None, None, "unavailable", "-127", "45", "nan"])),
        hot,
        room,
        switch,
        outdoor,
        lambda: plant.call("button", "press", "button.floor_calibrate_mixing_valve"),
        lambda: hass.config_entries.async_reload(plant.entry.entry_id),
    ]
    longest = {OPEN: 0, CLOSE: 0}
    for _ in range(60):
        await rng.choice(actions)()
        await hass.async_block_till_done()
        for _ in range(rng.randint(1, 60)):
            await plant.run(1)
            for relay in longest:
                longest[relay] = longest[relay] + 1 if plant.is_on(relay) else 0
                assert longest[relay] <= 32
    assert not [record for record in caplog.records if record.levelname == "ERROR"]


async def _start_flow(hass):
    flow = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": SOURCE_USER}
    )
    return await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"next_step_id": "shunt"}
    )


ENTITIES = {"water_sensor": WATER, "outdoor_sensor": OUTDOOR}


async def test_config_and_options_flow(plant, hass):
    plant.set(WATER, 30)
    plant.set(OUTDOOR, 0)
    flow = await _start_flow(hass)
    configure = hass.config_entries.flow.async_configure
    relays = {"open_relay": OPEN, "close_relay": CLOSE}
    result = await configure(flow["flow_id"], {"name": "Floor", **ENTITIES, **relays})
    assert result["step_id"] == "curve"
    result = await configure(flow["flow_id"], {"min_water": 45, "max_water": 40})
    assert result["errors"] == {"base": "water_limits"}
    result = await configure(flow["flow_id"], {"curve_slope": 0.4})
    assert result["step_id"] == "motor"
    result = await configure(flow["flow_id"], {"running_seconds": 240})
    await hass.async_block_till_done()
    assert result["type"] is FlowResultType.CREATE_ENTRY
    entry = result["result"]
    assert entry.options["type"] == "shunt"
    assert hass.states.get("number.floor_curve_slope").state == "0.4"
    assert hass.states.get("climate.floor") is None

    flow = await hass.config_entries.options.async_init(entry.entry_id)
    assert flow["step_id"] == "shunt"
    configure = hass.config_entries.options.async_configure
    await configure(flow["flow_id"], {**ENTITIES, **relays})
    await configure(flow["flow_id"], {"max_water": 38})
    await configure(flow["flow_id"], {})
    await hass.async_block_till_done()
    assert entry.options["max_water"] == 38
    assert entry.runtime_data.curve.maximum == 38


@pytest.mark.parametrize(
    ("outputs", "error"),
    [
        ({}, "motor_outputs"),
        ({"open_relay": OPEN}, "motor_outputs"),
        (
            {"open_relay": OPEN, "close_relay": CLOSE, "motor_cover": "cover.x"},
            "motor_outputs",
        ),
        ({"open_relay": OPEN, "close_relay": OPEN}, "same_actuator"),
        ({"open_relay": OPEN, "close_relay": CLOSE, "pump": CLOSE}, "same_actuator"),
    ],
)
async def test_flow_errors(plant, hass, outputs, error):
    flow = await _start_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"], {"name": "Floor", **ENTITIES, **outputs}
    )
    assert result["errors"] == {"base": error}


async def test_outputs_cannot_be_used_twice(plant, hass):
    await plant.setup()
    flow = await _start_flow(hass)
    result = await hass.config_entries.flow.async_configure(
        flow["flow_id"],
        {"name": "Two", **ENTITIES, "open_relay": OPEN, "close_relay": PUMP},
    )
    assert result["errors"] == {"base": "valve_in_use"}
