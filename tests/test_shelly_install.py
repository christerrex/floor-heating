"""Install the failsafe script on a simulated Shelly through Home Assistant."""

from datetime import timedelta
import json
from types import SimpleNamespace

from homeassistant.config_entries import ConfigEntryState
from homeassistant.helpers import entity_registry as er, issue_registry as ir
import pytest
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    async_fire_time_changed,
    mock_integration,
)

from custom_components.smart_floor_heating.const import DOMAIN
from custom_components.smart_floor_heating.shelly_failsafe import (
    SCRIPT_FILE,
    SCRIPT_NAME,
    build_script,
)

from .test_shelly_script import MOCK, quickjs
from .test_shunt import CLOSE, OPEN, Plant, plant  # noqa: F401

STATE = "sensor.floor_failsafe_on_the_shelly"


class FakeShelly:
    """The connection of the Shelly integration to a Shelly with scripts."""

    def __init__(self, quote=True):
        self.connected = True
        self.scripts = {1: {"name": "Mine", "enable": True, "code": "", "js": None}}
        self.methods = []
        self.broken = False
        self.quote = quote

    @property
    def ours(self):
        return next(
            (item for item in self.scripts.values() if item["name"] == SCRIPT_NAME),
            None,
        )

    async def call_rpc(self, method, params=None):
        self.methods.append(method)
        if self.broken:
            raise RuntimeError("Unexpected error in the library")
        params = params or {}
        script = self.scripts.get(params.get("id"))
        if method == "Script.List":
            return {
                "scripts": [
                    {"id": key, "name": item["name"], "running": item["js"] is not None}
                    for key, item in self.scripts.items()
                ]
            }
        if method == "Script.Create":
            key = max(self.scripts) + 1
            self.scripts[key] = {
                "name": params["name"],
                "enable": False,
                "code": "",
                "js": None,
            }
            return {"id": key}
        if method == "Script.PutCode":
            assert len(params["code"]) <= 1024
            assert script["js"] is None
            before = script["code"] if params["append"] else ""
            script["code"] = before + params["code"]
        elif method == "Script.SetConfig":
            script["enable"] = params["config"]["enable"]
        elif method == "Script.Start":
            assert script["js"] is None
            script["js"] = quickjs.Context()
            script["js"].eval(MOCK)
            script["js"].eval(script["code"])
        elif method == "Script.Stop":
            script["js"] = None
        elif method == "Script.Delete":
            del self.scripts[params["id"]]
        elif method == "Script.Eval":
            if script["js"] is None:
                raise RuntimeError("Not running")
            result = script["js"].eval(params["code"])
            return {"result": json.dumps(result) if self.quote else result}
        else:
            raise AssertionError(method)
        return {}

    def value(self, name):
        return self.ours["js"].eval(name)


@pytest.fixture
def shelly(hass):
    """Register the relays and the sensor as entities of one Shelly."""
    return connect(hass, FakeShelly())


async def _unload(hass, entry):
    return True


def connect(hass, device):
    mock_integration(hass, MockModule("shelly", async_unload_entry=_unload))
    entry = MockConfigEntry(domain="shelly", title="Shelly")
    entry.add_to_hass(hass)
    entry.mock_state(hass, ConfigEntryState.LOADED)
    entry.runtime_data = SimpleNamespace(rpc=SimpleNamespace(device=device))
    registry = er.async_get(hass)
    for domain, key, name in (
        ("switch", "AABB-switch:0", "shunt_open"),
        ("switch", "AABB-switch:1", "shunt_close"),
        ("cover", "AABB-cover:0", "shunt"),
        ("sensor", "AABB-temperature:100-temperature_tc", "supply"),
        ("sensor", "AABB-switch:0-temperature", "internal"),
    ):
        registry.async_get_or_create(
            domain, "shelly", key, suggested_object_id=name, config_entry=entry
        )
    device.entry = entry
    return device


OPTIONS = {
    "open_relay": "switch.shunt_open",
    "close_relay": "switch.shunt_close",
    "shelly_script": True,
}


async def setup(plant, **options):  # noqa: F811
    for relay in ("switch.shunt_open", "switch.shunt_close", "cover.shunt"):
        plant.hass.states.async_set(relay, "off")
    await plant.setup(**{**OPTIONS, **options})


async def minutes(plant, count):  # noqa: F811
    for _ in range(count * 6):
        plant.freezer.tick(timedelta(seconds=10))
        async_fire_time_changed(plant.hass)
        await plant.hass.async_block_till_done()


async def test_installs_and_informs_the_script(plant, hass, shelly):  # noqa: F811
    await setup(plant, running_seconds=240, max_water=38)
    await minutes(plant, 2)
    assert shelly.ours["enable"]
    assert shelly.value("CONFIG.profile") == "switch"
    assert shelly.value("CONFIG.openOutput") == 0
    assert shelly.value("CONFIG.closeOutput") == 1
    assert shelly.value("CONFIG.waterSensor") == 100
    assert shelly.value("CONFIG.runningTime") == 240
    assert shelly.value("CONFIG.maxWater") == 38
    assert shelly.value("CONFIG.http") is False
    assert shelly.value("state.target") == 36.5
    assert shelly.value("state.fallback") == 36.5
    assert shelly.value("state.heating") is True
    assert shelly.value("endpoint") is None
    assert hass.states.get(STATE).state == "starting"
    shelly.ours["js"].eval("timer()")
    await minutes(plant, 1)
    assert hass.states.get(STATE).state == "standby"

    # It is installed once, and the other script is left alone.
    for method in ("Script.Create", "Script.Start", "Script.SetConfig"):
        assert shelly.methods.count(method) == 1
    assert shelly.scripts[1]["name"] == "Mine"

    await plant.call("switch", "turn_off", "switch.floor_heating")
    await minutes(plant, 1)
    assert shelly.value("state.heating") is False


async def test_cover_profile_and_unquoted_answers(plant, hass):  # noqa: F811
    shelly = connect(hass, FakeShelly(quote=False))
    await setup(plant, open_relay=None, close_relay=None, motor_cover="cover.shunt")
    await minutes(plant, 2)
    assert shelly.value("CONFIG.profile") == "cover"
    assert hass.states.get(STATE).state == "starting"


async def test_script_is_updated_only_when_something_changed(
    plant,  # noqa: F811
    hass,
    shelly,
):
    await setup(plant)
    await minutes(plant, 2)
    writes = shelly.methods.count("Script.PutCode")
    entry_id = plant.entry.entry_id
    assert await hass.config_entries.async_reload(entry_id)
    await minutes(plant, 2)
    assert shelly.methods.count("Script.PutCode") == writes

    options = {**plant.entry.options, "running_seconds": 60}
    hass.config_entries.async_update_entry(plant.entry, options=options)
    assert await hass.config_entries.async_reload(entry_id)
    await minutes(plant, 2)
    assert shelly.methods.count("Script.PutCode") == 2 * writes
    assert shelly.value("CONFIG.runningTime") == 60
    assert len(shelly.scripts) == 2


async def test_stopped_script_is_started_again(plant, hass, shelly):  # noqa: F811
    await setup(plant)
    await minutes(plant, 2)
    shelly.ours["js"] = None
    await minutes(plant, 3)
    assert hass.states.get(STATE).state == "starting"
    assert shelly.methods.count("Script.Create") == 1
    assert shelly.methods.count("Script.SetConfig") == 1


async def test_problems_are_reported_and_not_repeated_too_often(
    plant,  # noqa: F811
    hass,
    shelly,
    caplog,
):
    """An error in someone else's code must not stop the mixing valve."""
    shelly.broken = True
    await setup(plant)
    await minutes(plant, 20)
    assert hass.states.get(STATE).state == "no_contact"
    issues = [key[1] for key in ir.async_get(hass).issues if key[0] == DOMAIN]
    assert any(issue.startswith("failsafe_script") for issue in issues)
    assert plant.status not in ("unknown", "unavailable")
    assert "Traceback" not in caplog.text
    assert len(shelly.methods) <= 25
    shelly.broken = False
    await minutes(plant, 31)
    assert hass.states.get(STATE).state == "starting"
    issues = [key[1] for key in ir.async_get(hass).issues if key[0] == DOMAIN]
    assert not any(issue.startswith("failsafe_script") for issue in issues)


async def test_removed_when_turned_off(plant, hass, shelly):  # noqa: F811
    await setup(plant)
    await minutes(plant, 2)
    shelly.connected = False
    options = {**plant.entry.options, "shelly_script": False}
    hass.config_entries.async_update_entry(plant.entry, options=options)
    assert await hass.config_entries.async_reload(plant.entry.entry_id)
    await minutes(plant, 2)
    assert shelly.ours
    # It is remembered until the Shelly can be reached.
    shelly.connected = True
    await minutes(plant, 2)
    assert not shelly.ours
    assert shelly.scripts[1]["name"] == "Mine"
    shelly.methods.clear()
    await minutes(plant, 5)
    assert not shelly.methods


@pytest.mark.parametrize("connected", [True, False])
async def test_removed_with_the_mixing_valve(
    plant,  # noqa: F811
    hass,
    shelly,
    caplog,
    connected,
):
    await setup(plant)
    await minutes(plant, 2)
    shelly.connected = connected
    assert await hass.config_entries.async_remove(plant.entry.entry_id)
    assert bool(shelly.ours) is not connected
    assert ("could not be removed" in caplog.text) is not connected


async def test_nothing_is_sent_when_not_wanted(plant, hass, shelly):  # noqa: F811
    await setup(plant, shelly_script=False)
    await minutes(plant, 5)
    assert not shelly.methods
    assert hass.states.get(STATE) is None


async def test_flow_requires_one_shelly(plant, hass, shelly):  # noqa: F811
    flow = await hass.config_entries.flow.async_init(DOMAIN, context={"source": "user"})
    configure = hass.config_entries.flow.async_configure
    await configure(flow["flow_id"], {"next_step_id": "shunt"})
    entities = {
        "name": "Floor",
        "water_sensor": "sensor.supply",
        "outdoor_sensor": "sensor.outdoor",
        "open_relay": OPEN,
        "close_relay": CLOSE,
    }
    await configure(flow["flow_id"], entities)
    await configure(flow["flow_id"], {})
    result = await configure(flow["flow_id"], {"shelly_script": True})
    assert result["errors"] == {"base": "script_needs_shelly"}
    result = await configure(flow["flow_id"], {"shelly_script": False})
    assert result["type"] == "create_entry"


def test_installed_code_is_small_and_plain():
    source = SCRIPT_FILE.read_text("utf-8")
    code, build = build_script(source, {"runningTime": 60})
    assert code.isascii()
    assert "//" not in code
    assert f'var BUILD = "{build}"' in code
    assert "runningTime: 60" in code
    assert len(code) < 9000
    assert build_script(source, {"runningTime": 61})[1] != build
