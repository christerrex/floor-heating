"""Run the Shelly script in a JavaScript engine with a simulated Shelly and shunt."""

import json
from pathlib import Path
import re

from homeassistant.setup import async_setup_component
from homeassistant.util.yaml import parse_yaml
import pytest

from .plants import Shunt

quickjs = pytest.importorskip("quickjs")

ROOT = Path(__file__).parents[1]
SCRIPT = (
    ROOT / "custom_components" / "smart_floor_heating" / "shelly" / "shunt_failsafe.js"
).read_text("utf-8")
GUIDE = (ROOT / "docs" / "SHELLY-SCRIPT.md").read_text("utf-8")

MOCK = """
var calls = [], printed = [], sensor = {tC: 27}, store = {}, failing = {};
var timer = null, endpoint = null;
function print() { printed.push(Array.prototype.join.call(arguments, " ")); }
var Timer = {set: function (ms, repeat, callback) { timer = callback; }};
var HTTPServer = {registerEndpoint: function (name, callback) { endpoint = callback; }};
var Shelly = {
  getComponentStatus: function (type, id) {
    return type === "temperature" && id === 100 ? sensor : null;
  },
  call: function (method, params, callback) {
    if (failing[method]) { callback(null, -1, "failed"); return; }
    if (method === "KVS.Set") store[params.key] = params.value;
    else if (method === "KVS.Get") {
      if (params.key in store) callback({value: store[params.key]}, 0);
      else callback(null, -105, "not found");
      return;
    } else calls.push([method, params]);
    if (callback) callback({}, 0);
  }
};
function request(query) {
  var response = {send: function () {}};
  endpoint({query: query}, response);
  return JSON.stringify([response.code, JSON.parse(response.body)]);
}
"""


class Device:
    """A Shelly that runs the script and turns the simulated valve."""

    def __init__(self, plant, *, profile="cover", stored=None, **config):
        self.plant = plant
        self.js = quickjs.Context()
        self.js.eval(MOCK)
        if stored:
            self.js.eval(f'store["shunt_failsafe"] = "{stored}"')
        script = SCRIPT
        for key, value in {"profile": profile, **config}.items():
            script, count = re.subn(
                rf"(\n  {key}: )[^,\n/]+?(,?\s*//)",
                lambda match, value=value: match[1] + json.dumps(value) + match[2],
                script,
            )
            assert count == 1, key
        self.js.eval(script)
        self.outputs = {"open": 0.0, "close": 0.0}  # Seconds left
        self.pulses = []
        self.time = 0
        self.report = True
        self.heartbeat = None

    def request(self, query=""):
        code, body = json.loads(self.js.eval(f"request({json.dumps(query)})"))
        return code, body

    @property
    def mode(self):
        return self.request()[1]["mode"]

    def _handle(self, method, params):
        names = {0: "open", 1: "close"}
        if method.startswith("Cover."):
            name = {"Cover.Open": "open", "Cover.Close": "close"}[method]
            self.outputs = {"open": 0.0, "close": 0.0, name: params["duration"]}
            self.pulses.append((name, params["duration"]))
        elif params["on"]:
            name = names[params["id"]]
            self.outputs[name] = params["toggle_after"]
            self.pulses.append((name, params["toggle_after"]))
        else:
            self.outputs[names[params["id"]]] = 0.0

    def run(self, seconds):
        """Advance; return the water temperatures."""
        trace = []
        for _ in range(seconds):
            if self.heartbeat and self.time % 60 == 0:
                assert self.request(self.heartbeat)[0] == 200
            if self.time % 10 == 0:
                if self.report:
                    self.js.eval(f"sensor = {{tC: {self.plant.measured}}}")
                self.js.eval("timer()")
                for method, params in json.loads(
                    self.js.eval("JSON.stringify(calls.splice(0))")
                ):
                    self._handle(method, params)
            assert not (self.outputs["open"] and self.outputs["close"])
            turn = 0.0
            for name, sign in (("open", 1), ("close", -1)):
                on = min(self.outputs[name], 1)
                self.outputs[name] -= on
                turn += sign * on
            self.plant.step(turn)
            _ = self.plant.measured
            trace.append(self.plant.water)
            self.time += 1
        return trace


def shunt(**values):
    return Shunt(**{"position": 0.1, "threshold": 0.5, **values})


def test_does_nothing_while_home_assistant_is_alive():
    device = Device(shunt())
    device.heartbeat = "target=35&heating=1"
    device.run(4 * 3600)
    assert device.mode == "standby"
    assert not device.pulses


@pytest.mark.parametrize("profile", ["cover", "switch"])
@pytest.mark.parametrize("hot", [45, 55, 70])
@pytest.mark.parametrize("running", [60, 120, 240])
def test_takes_over_and_keeps_the_temperature(profile, hot, running):
    device = Device(
        shunt(hot=hot, running=running), profile=profile, runningTime=running
    )
    device.heartbeat = "target=35&heating=1"
    device.run(590)
    device.heartbeat = None
    device.run(540)
    assert not device.pulses
    trace = device.run(4 * 3600)
    assert device.mode == "failsafe"
    assert all(abs(water - 35) < 1.6 for water in trace[2 * 3600 :])
    assert max(seconds for _, seconds in device.pulses) <= 20


def test_home_assistant_comes_back():
    device = Device(shunt())
    device.request("target=35")
    device.run(1800)
    assert device.pulses
    device.heartbeat = "target=36"
    device.run(60)
    device.pulses.clear()
    device.run(3600)
    assert device.mode == "standby"
    assert not device.pulses


def test_without_any_target_and_after_a_long_time():
    device = Device(shunt(position=0.0))
    trace = device.run(4 * 3600)
    assert abs(trace[-1] - 28) < 1.6
    device = Device(shunt(position=0.0), maxAge=7200)
    device.request("target=36")
    assert abs(device.run(7100)[-1] - 36) < 1.6
    assert abs(device.run(4 * 3600)[-1] - 28) < 1.6


def test_target_survives_a_power_cut():
    device = Device(shunt())
    device.heartbeat = "target=33.4&heating=1"
    device.run(120)
    stored = device.js.eval('store["shunt_failsafe"]')
    assert stored == "1,33"
    assert Device(shunt(), stored=stored).request()[1]["target"] == 33
    assert Device(shunt(), stored="rubbish").request()[1]["target"] == 28


def test_flash_memory_is_spared():
    device = Device(shunt())
    writes = 0
    last = None
    for minute in range(24 * 60):
        device.request(f"target={25 + minute % 10}")
        device.run(60)
        value = device.js.eval('store["shunt_failsafe"]')
        writes += value != last
        last = value
    assert writes <= 25


def test_target_is_limited():
    device = Device(shunt())
    assert device.request("target=65")[1]["target"] == 40
    assert device.request("target=abc")[0] == 400
    assert device.request("target=500")[0] == 400
    assert device.request("target=10")[1]["target"] == 20


@pytest.mark.parametrize("alive", [True, False])
def test_too_hot_water_closes_the_valve(alive):
    plant = shunt(hot=75, position=0.6)
    device = Device(plant)
    if alive:
        device.heartbeat = "target=35"
    device.run(300)
    assert plant.water < 46
    assert {name for name, _ in device.pulses} == {"close"}


def test_closed_valve_is_not_driven_all_the_time():
    plant = shunt(returned=60, water=60.0)
    device = Device(plant)
    device.run(3600)
    assert device.mode == "too_hot"
    assert plant.position == 0
    assert sum(seconds for _, seconds in device.pulses) < 900


@pytest.mark.parametrize("value", ["null", "{}", "{tC: null}", "{tC: -127}"])
def test_sensor_fault(value):
    plant = shunt()
    device = Device(plant)
    device.request("target=35")
    device.run(2400)
    device.report = False
    device.js.eval(f"sensor = {value}")
    device.run(400)
    assert device.mode == "sensor_fault"
    assert plant.position == 0


def test_heating_turned_off():
    plant = shunt()
    device = Device(plant)
    device.request("target=35&heating=0")
    device.run(1200)
    assert device.mode == "heating_off"
    assert plant.position == 0


def test_no_hot_water():
    """The valve must not open completely while there is nothing to mix in."""
    plant = shunt(hot=28, position=0.2)
    device = Device(plant)
    device.request("target=35")
    device.run(10 * 3600)
    assert plant.position < 0.75
    # The heat returns.
    plant.hot = 55
    trace = device.run(3 * 3600)
    assert sum(water > 45 for water in trace) < 180
    assert abs(trace[-1] - 35) < 1.6


def test_never_starts_when_the_other_output_may_be_on():
    device = Device(shunt(), profile="switch")
    device.js.eval('failing["Switch.Set"] = true')
    device.run(1800)
    assert not device.pulses
    assert "command failed" in device.js.eval("printed.join()")


def test_only_simple_javascript():
    """The interpreter of a Shelly does not support all of the language."""
    code = re.sub(r"//.*", "", SCRIPT)
    for word in ("=>", "`", "class ", "let ", "const ", "async ", "...", "?."):
        assert word not in code


async def test_example_for_home_assistant(hass, aioclient_mock):
    """The configuration in the guide must work as it is written."""
    block = re.search(r"```yaml\n(rest_command:.*?)```", GUIDE, re.DOTALL)[1]
    config = parse_yaml(block)
    url = "http://192.168.1.50/script/1/heartbeat?target=36.5&heating="
    aioclient_mock.get(url + "1")
    aioclient_mock.get(url + "0")
    hass.states.async_set("sensor.floor_mixing_valve_status", "regulating")
    hass.states.async_set("sensor.floor_target_water_temperature", "36.5")
    assert await async_setup_component(hass, "rest_command", config)
    assert await async_setup_component(hass, "automation", config)
    await hass.async_block_till_done()

    async def trigger():
        aioclient_mock.mock_calls.clear()
        await hass.services.async_call(
            "automation",
            "trigger",
            {"entity_id": "automation.shunt_heartbeat", "skip_condition": False},
            blocking=True,
        )
        await hass.async_block_till_done()
        return [str(call[1]) for call in aioclient_mock.mock_calls]

    assert await trigger() == [url + "1"]
    hass.states.async_set("sensor.floor_mixing_valve_status", "no_heating_needed")
    assert await trigger() == [url + "0"]
    # A broken integration must be noticed by the Shelly.
    hass.states.async_set("sensor.floor_mixing_valve_status", "unavailable")
    assert await trigger() == []
    await hass.services.async_call(
        "automation", "turn_off", {"entity_id": "automation.shunt_heartbeat"}
    )
    await hass.async_block_till_done()
