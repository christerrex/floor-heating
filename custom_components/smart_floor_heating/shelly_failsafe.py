"""Install the failsafe script on a Shelly and send it signs of life.

The connection of the Shelly integration is used, so that no address or password is
needed. That connection is not a public interface. Everything here therefore copes
with it being changed or missing: the mixing valve works without the script.
"""

from __future__ import annotations

from collections.abc import Mapping
from enum import StrEnum
import hashlib
import json
import logging
from pathlib import Path
import re
import time
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from .const import (
    CONF_CLOSE_RELAY,
    CONF_MAX_WATER,
    CONF_MIN_WATER,
    CONF_MOTOR_COVER,
    CONF_OPEN_RELAY,
    CONF_RUNNING_SECONDS,
    CONF_WATER_SENSOR,
)

_LOGGER = logging.getLogger(__name__)

SCRIPT_FILE = Path(__file__).parent / "shelly" / "shunt_failsafe.js"
SCRIPT_NAME = "Home Assistant shunt failsafe"
CHUNK = 1024
# Time between signs of life. The script takes over after 10 minutes of silence.
BEAT_SECONDS = 60
# A failed installation is not repeated more often, to spare the flash memory.
INSTALL_RETRY = 1800
# Failed contacts before the user is told.
FAILURES_BEFORE_ISSUE = 15


class FailsafeState(StrEnum):
    """What the script on the Shelly is doing."""

    NO_CONTACT = "no_contact"
    STARTING = "starting"
    STANDBY = "standby"
    FAILSAFE = "failsafe"
    TOO_HOT = "too_hot"
    HEATING_OFF = "heating_off"
    SENSOR_FAULT = "sensor_fault"


def _component(hass: HomeAssistant, entity_id: str, kind: str) -> tuple[str, int]:
    """Return the config entry and the component number of a Shelly entity."""
    entity = er.async_get(hass).async_get(entity_id)
    if entity is None or entity.platform != "shelly" or not entity.config_entry_id:
        raise HomeAssistantError(f"{entity_id} does not belong to a Shelly")
    match = re.search(rf"\b{kind}:(\d+)", entity.unique_id)
    if match is None:
        raise HomeAssistantError(f"{entity_id} is not a {kind} of a Shelly")
    return entity.config_entry_id, int(match[1])


def script_settings(
    hass: HomeAssistant, options: Mapping[str, Any]
) -> tuple[str, dict[str, Any]]:
    """Return the Shelly config entry and the settings of the script.

    Raises HomeAssistantError if the motor and the sensor are not on one Shelly.
    """
    entry_id, sensor = _component(hass, options[CONF_WATER_SENSOR], "temperature")
    settings: dict[str, Any] = {"waterSensor": sensor}
    if cover := options.get(CONF_MOTOR_COVER):
        entries = {_component(hass, cover, "cover")[0]}
        settings["profile"] = "cover"
    else:
        open_entry, settings["openOutput"] = _component(
            hass, options[CONF_OPEN_RELAY], "switch"
        )
        close_entry, settings["closeOutput"] = _component(
            hass, options[CONF_CLOSE_RELAY], "switch"
        )
        entries = {open_entry, close_entry}
        settings["profile"] = "switch"
    if entries != {entry_id}:
        raise HomeAssistantError("The motor and the sensor are not on the same Shelly")
    settings["runningTime"] = options[CONF_RUNNING_SECONDS]
    settings["minWater"] = options[CONF_MIN_WATER]
    settings["maxWater"] = options[CONF_MAX_WATER]
    settings["http"] = False
    return entry_id, settings


def build_script(source: str, settings: dict[str, Any]) -> tuple[str, str]:
    """Return the script with its settings, without comments, and its fingerprint."""
    for key, value in settings.items():
        source, count = re.subn(
            rf"(?m)^(  {key}: )[^,\n/]+?(?=,?\s*(//|$))",
            lambda match, value=value: match[1] + json.dumps(value),
            source,
        )
        if count != 1:
            raise HomeAssistantError(f"The script has no setting {key}")
    lines = (re.sub(r"(^|\s+)//.*", "", line).rstrip() for line in source.splitlines())
    code = "\n".join(line for line in lines if line) + "\n"
    build = hashlib.sha256(code.encode()).hexdigest()[:12]
    return code.replace('var BUILD = "manual"', f'var BUILD = "{build}"'), build


class ShellyFailsafe:
    """Keep the script of one mixing valve installed and informed."""

    def __init__(self, hass: HomeAssistant, options: Mapping[str, Any]) -> None:
        """Initialise; nothing is sent before the first `async_beat`."""
        self._hass = hass
        self._options = options
        self._script: int | None = None  # Verified script number
        self._next_install = 0.0
        self.state = FailsafeState.NO_CONTACT
        self.failures = 0

    def _device(self, entry_id: str) -> Any:
        """Return the connection of the Shelly integration."""
        entry = self._hass.config_entries.async_get_entry(entry_id)
        if entry is None or entry.state is not ConfigEntryState.LOADED:
            raise HomeAssistantError("The Shelly integration is not ready")
        coordinator = getattr(getattr(entry, "runtime_data", None), "rpc", None)
        device = getattr(coordinator, "device", None)
        if device is None or not device.connected:
            raise HomeAssistantError("The Shelly is not connected")
        return device

    async def _async_find(self, device: Any) -> dict[str, Any] | None:
        """Return the entry of our script in the list of the Shelly."""
        scripts = (await device.call_rpc("Script.List"))["scripts"]
        return next((item for item in scripts if item["name"] == SCRIPT_NAME), None)

    async def _async_eval(self, device: Any, script: int, code: str) -> str:
        """Evaluate code in the running script; return the result as a word."""
        result = await device.call_rpc("Script.Eval", {"id": script, "code": code})
        return str(result.get("result")).strip("\"' ")

    async def _async_verify(self, device: Any, settings: dict[str, Any]) -> int:
        """Return the number of the running script; install it if needed."""
        source = await self._hass.async_add_executor_job(SCRIPT_FILE.read_text, "utf-8")
        code, build = build_script(source, settings)
        if found := await self._async_find(device):
            script = found["id"]
            if not found.get("running"):
                await device.call_rpc("Script.Start", {"id": script})
            if await self._async_eval(device, script, "BUILD") == build:
                return script
        now = time.monotonic()
        if now < self._next_install:
            raise HomeAssistantError("Waiting before the next installation")
        self._next_install = now + INSTALL_RETRY
        return await self._async_install(device, code, build)

    async def _async_install(self, device: Any, code: str, build: str) -> int:
        """Upload and start the script, and make the Shelly start it at power on."""
        if found := await self._async_find(device):
            script = found["id"]
            await device.call_rpc("Script.Stop", {"id": script})
        else:
            created = await device.call_rpc("Script.Create", {"name": SCRIPT_NAME})
            script = created["id"]
        for start in range(0, len(code), CHUNK):
            await device.call_rpc(
                "Script.PutCode",
                {
                    "id": script,
                    "code": code[start : start + CHUNK],
                    "append": start > 0,
                },
            )
        await device.call_rpc(
            "Script.SetConfig", {"id": script, "config": {"enable": True}}
        )
        await device.call_rpc("Script.Start", {"id": script})
        if await self._async_eval(device, script, "BUILD") != build:
            raise HomeAssistantError("The script does not answer after installation")
        _LOGGER.info("Installed the shunt failsafe as script %s", script)
        return script

    async def async_beat(self, target: float, heating: bool, fallback: float) -> None:
        """Tell the script that Home Assistant is in control, and what it wants."""
        try:
            entry_id, settings = script_settings(self._hass, self._options)
            device = self._device(entry_id)
            if self._script is None:
                self._script = await self._async_verify(device, settings)
            answer = await self._async_eval(
                device,
                self._script,
                f"beat({target:.1f}, {'true' if heating else 'false'}, {fallback:.1f})",
            )
            self.state = FailsafeState(answer)
        except Exception as err:
            # Also errors of the Shelly library, which is not ours.
            _LOGGER.debug("No contact with the failsafe script: %r", err)
            self._script = None
            self.state = FailsafeState.NO_CONTACT
            self.failures += 1
        else:
            self.failures = 0

    async def async_remove(self) -> bool:
        """Delete the script, which would otherwise take over; return success."""
        try:
            entry_id, _ = script_settings(self._hass, self._options)
            device = self._device(entry_id)
            if found := await self._async_find(device):
                if found.get("running"):
                    await device.call_rpc("Script.Stop", {"id": found["id"]})
                await device.call_rpc("Script.Delete", {"id": found["id"]})
        except Exception as err:
            _LOGGER.debug("Could not remove the failsafe script: %r", err)
            return False
        self._script = None
        return True
