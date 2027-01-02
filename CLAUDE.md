# CLAUDE.md

Everything needed to continue working on this project in a new session.

## Rules

- **Always update all documentation in the same change as the code.** See the checklist below. This is a standing instruction from the user.
- Talk to the user (Christer) in **Swedish**. Code, comments and all documentation are in **English**. The user interface is in English, Swedish and Finnish.
- Run `scripts/check.sh` after every change. Report failures honestly, and do not loosen a test to make it pass without understanding why it failed.
- Do not commit, push or publish unless the user asks.
- Keep `requirements` in `manifest.json` empty.
- The repository is **public**. Never write names of the user's entities, addresses, places or e-mail in it.

## What this is

A Home Assistant custom integration, `smart_floor_heating` ("Smart Floor Heating Thermostat"), for hydronic floor heating with on/off valve actuators. Version **0.8.0**, MIT license, Christer Rex.

What the user has asked for, in order of priority:

1. The room temperature is as **even as possible at the target**. The number of valve movements is *not* to be minimised.
2. No overshoot when the target is raised: use the heat stored in the floor and an integral part, and close early.
3. The thermostat learns how fast the room reacts. An initial hysteresis is used until then.
4. Comfort cycles open the valve at intervals, so that the floor is not cold in a warm room.
5. Manual opening and closing for a time. Adjustable time for full opening and closing.
6. Failsafe mode, open or closed, when the temperature is unavailable.
7. Mixing valve (shunt) with a heating curve. The user has an **ESBE ARA600 3-point motor on a Shelly 2PM** (two relays), and **only the supply sensor** (DS18B20) on a **Shelly Plus Add-on**. The outdoor sensor comes from elsewhere, so the script on the Shelly does not know the outdoor temperature. Pump and indoor sensor are optional. It **also supplies rooms without thermostats**: thermostats may only *raise* the water temperature, by a couple of degrees, and never lower it. The indoor sensor may do both. The user's **circulation pump always runs, also in summer**, to move surplus heat from the upper floor to the basement, and is not controlled by Home Assistant. There are thermostats on the upper floor; the summer function *surplus heat* is made for this house. The heat source is a **heat pump without a buffer tank** that runs 15 to 25 minutes at a time at 0 °C outdoors. Another circuit with radiators in cool rooms always circulates, so colder water can come from there. The user has a `binary_sensor` that is on when it heats the house, and off when it makes tap water.
8. No safety risks, crashes or waste of resources in Home Assistant.

## Files

| Path | Content |
| --- | --- |
| `custom_components/smart_floor_heating/predictor.py` | Thermal model, learning, predictive control. No Home Assistant imports. |
| `.../mixing.py` | Heating curve and mixing valve control. No Home Assistant imports. |
| `.../shunt_controller.py` | One mixing valve: motor pulses, flow, pump, faults, storage. |
| `.../shelly_failsafe.py`, `shelly/shunt_failsafe.js` | Failsafe script on the Shelly, and its installation. |
| `.../readings.py` | Shared reading of temperature sensors. |
| `.../valve.py` | Estimated valve position. No Home Assistant imports. |
| `.../controller.py` | One zone: rules, timers, faults, storage, repair issue, actuator commands. |
| `.../climate.py`, `number.py`, `sensor.py`, `switch.py`, `button.py`, `entity.py` | Thin entities on top of either controller. |
| `.../config_flow.py`, `const.py`, `compat.py` | Settings, defaults and limits, `probatio`/`voluptuous`. |
| `.../translations/en.json`, `sv.json`, `fi.json` | User interface texts. English is the source. |
| `.../services.yaml`, `icons.json` | Actions, icons. |
| `tests/` | `test_predictor` (model in 4 simulated rooms), `test_thermostat`, `test_config_flow`, `test_robustness` (faults, load, random events), `test_translations` (all languages complete), `test_icon`, `test_surplus` (circulation in summer), `test_heat_source` (heat pump in short runs), `test_mixing` (curve and control), `test_shunt` (mixing valve in Home Assistant), `test_together` (thermostat, room and mixing valve), `test_shelly_script` (the script in a JavaScript engine), `test_shelly_install`. `plants.py` simulates the mixing valve, `test_simulation` (whole integration). `rooms.py` is the room simulator. |
| `docs/DESIGN.md` | Model, formulas, control rules, simulation results. |
| `.../brand/` | The icon as PNG, rendered from `docs/images/icon.svg` by `scripts/render_icon.py`. |
| `.github/workflows/tests.yml` | Runs `scripts/check.sh`, and `scripts/check_newest.sh` every week. |
| `docs/INSTALL-SHUNT.md` | Wiring and commissioning of the ESBE motor, Shelly 2PM and add-on. Its two diagrams, `docs/images/shunt-*.svg`, are edited by hand. |
| `docs/generate_charts.py` | Draws `docs/images/*.svg` from simulations. |
| `CHANGELOG.md` | Changes in every version. |
| `SECURITY.md` | Safety, security, modules, load, future risks, release checklist. |

## Documentation checklist

| Change | Update |
| --- | --- |
| Setting | `const.py` default, `config_flow.py`, `translations/*.json` in every language (both `config` and `options`), settings table in `README.md` |
| Entity, attribute or action | `translations/*.json` in every language, `icons.json`, `services.yaml`, tables in `README.md`, entity count in `test_thermostat.py` |
| Control or learning | `docs/DESIGN.md`, "How the control works" in `README.md`, the charts and the numbers beside them, the results table in `DESIGN.md` |
| Mixing valve hardware, motor pulses or its settings | `docs/INSTALL-SHUNT.md`, `docs/SHELLY-SCRIPT.md` |
| Fault handling, modules or load | `SECURITY.md` |
| GitHub workflow | "Automatic checks" in `SECURITY.md` |
| Supported Home Assistant version | `hacs.json`, `README.md`, `SECURITY.md`, `requirements_test.txt`, `scripts/check.sh` |
| Every change that is delivered | `CHANGELOG.md` (under *Unreleased* until there is a new version): what changed since the last version, and what the user must do when updating. Version in `manifest.json`, here and in `SECURITY.md`; "Status" below. When the user asks for a commit of a new version, tag it `vX.Y.Z`. HACS only shows version numbers if there is also a *release* on GitHub: remind the user. |

## Commands

```bash
scripts/check_newest.sh                 # Tests with the newest Home Assistant version
scripts/check.sh                        # All checks on both versions, about a minute when installed
P=~/.cache/golv-termostat/new-2026.10.4/bin
PYTHONDONTWRITEBYTECODE=1 $P/python -m pytest -q -p no:cacheprovider tests/test_thermostat.py
$P/ruff format --no-cache .
PYTHONDONTWRITEBYTECODE=1 $P/python -m docs.generate_charts
```

The first run of `check.sh` downloads about 1.3 GB to `~/.cache/golv-termostat`. Do not create a virtual environment in the project folder from the sandbox: the folder is shared with the user's Mac.

## Design decisions worth knowing

- Two-state model: floor heat `S` (0 to 1) and room temperature. `balance` is the integral part, estimated by an observer, so it does not wind up during a warm-up.
- Hysteresis is used for the first 12 measured hours, then the valve is modulated. In simulations this gave an RMS deviation of 0.05 °C, against 0.44 °C with fixed hysteresis.
- Ten floor time constants are fitted in parallel. Another one is only used with clear evidence, because a flickering sensor otherwise gives nonsense (`SWITCH_EVIDENCE`).
- Short valve phases give a more even temperature, therefore the default minimum cycle is 3 minutes.
- Frequent comfort cycles heat the room by themselves. They are limited by the excess temperature. This is a trade-off, not a bug.
- Learning pauses when the room is more than 0.5 °C above the target and 3 hours afterwards, because of stoves and sunshine. A *lowered* target must not cause a pause: the first attempt did, and made later warm-ups worse.
- The outdoor temperature was tested and rejected: it improved the result by at most 0.01 °C. See `docs/DESIGN.md`.
- A mixing valve is a config entry with `type: shunt`. Entries without a type are thermostats.
- The mixing valve measures time with `time.monotonic()`. Never let both relays be on, never make a pulse longer than `MAX_PULSE` (the relay timer in the README depends on it), and always stop the motor when unloading.
- With a heat source sensor, never open or learn while the source is off (`HeatSourceControl`). The position from the last run is the best guess for the next one.
- The mixing valve informs its thermostats with `set_supply`. Never let a thermostat learn from, or keep a valve open for, water whose state is unknown or too old.
- Exercise of valves and pump uses real time in `shunt_controller.py`, unlike everything else there. Pump and mixing valve must never be exercised at the same time.
- The failsafe script: change `shelly/shunt_failsafe.js`, never the copy on the Shelly. It must be plain old JavaScript in ASCII, one setting per line in `CONFIG`, and comments only with `//`. Home Assistant reinstalls it when its fingerprint changes.
- `shelly_failsafe.py` uses `entry.runtime_data.rpc.device.call_rpc` of the Shelly integration, which is not a public interface. Check it when Home Assistant is updated. A script that is not wanted must always be removed, or it takes over the motor.
- The estimated valve position drifts. Never trust an estimated end against the measured temperature (`_try_end`, `_correct_drift` in `mixing.py`).
- Number entities write the curve to the entry options, so there is only one place for each value.
- Readings outside -40 to 60 °C are faults (a DS18B20 reports -127 or 85).
- When the clock is set back, all stored times are moved along (`_follow_clock`). **Add every new stored time there**, or in the clock handling of `PredictiveControl.advance`.
- `_save` runs when something changes, every 30 minutes and when Home Assistant stops. Unloading saves too, but Home Assistant does *not* unload integrations when it stops.
- New stored values must be optional when read in `_restore`, so that older data still loads.
- New settings must have a value in `DEFAULTS`, so that existing entries work.
- Existing thermostats keep their stored settings when a default changes. Tell the user.

## Pitfalls

- `habluetooth` is pinned only because the test plugin needs the version that belongs to its Home Assistant version (`package_constraints.txt`).
- Home Assistant uses `probatio` instead of `voluptuous` since some version during 2026. Import it from `compat.py`.
- `async_mock_service` for `switch` must be called *after* `zone.setup()`, which registers the real action.
- `freezer` also freezes `time.perf_counter`, so CPU time cannot be measured inside such a test.
- The sandbox cannot reach esbe.eu or shelly.cloud. The colours of the motor wires are therefore **not verified** and deliberately not stated in the guide. Ask the user for the wiring sheet before adding them.
- mypy reports two `arg-type` errors in `climate.py` for `vol.Optional`. They are harmless.
- The Docker image of hassfest does not exist for ARM; `check.sh` runs it from the source.

## Translations

- Use the words of Home Assistant itself (its `climate` and `valve` translations). Swedish: *sensor*, *ställdon*, *måltemperatur*. Finnish: *anturi*, *toimilaite*, *tavoitelämpötila*.
- The Swedish and Finnish texts were written by Claude. The Finnish ones have not been checked by a native speaker.

## Status

Done: everything above. 306 tests pass on Home Assistant 2026.10.4 and 304 on 2026.1.2, which does not support included icons.

Not done:

- The thermostats run in the user's house since version 0.7.0. The first real night showed a fault in the learning, which is corrected but not yet confirmed there. The mixing valve has not been tested on real hardware.
- The user puts screenshots in `screenshoots/`, which is ignored by git. Never commit them.
- Versions 0.5.0 to 0.7.0 are pushed. Version 0.8.0 is committed and tagged locally; check with `git status` whether it has been pushed.
- The **mixing valve control and the failsafe script are beta**, because the tests on the real Shelly are not finished. When the user confirms that they work, remove the beta marking from `README.md`, `docs/INSTALL-SHUNT.md`, `docs/SHELLY-SCRIPT.md`, `SECURITY.md` and the menu text in `translations/*.json`, and mention it in `CHANGELOG.md`. The branch is `main`. `origin` is the repository on GitHub, and the only remote. (The user's own git server was removed on request.) The links in `manifest.json` and `README.md` go to `github.com/christerrex/floor-heating`, the name that the user has chosen.

Suggested to the user, but not requested:

- A floor temperature sensor with a maximum temperature.
