# Changelog

The versions follow [semantic versioning](https://semver.org/). Before 1.0, a new minor version can change how the thermostat behaves.

## Unreleased

### Added

- *Give away surplus heat in summer*: a warm room keeps its valve open while the mixing valve gives no heat, so that circulating water carries heat to cooler rooms. Off by default. Needs a mixing valve (beta) and a pump that always runs.
- *Heat source is heating*: with a sensor for the heat pump, the mixing valve (beta) keeps its position between short runs, avoids too hot water at the start, and does not let colder water from other circuits cool the floor.

### Fixed

- Thermostats on a mixing valve learned a wrong model, and warned about insufficient heat, when they asked for heat while the mixing valve was closed for the summer.
- The boost from thermostats built up in summer, when it has no effect.

### Changed

- Summer or heating season is decided by the average outdoor temperature over 24 hours, so that a cool night in summer does not start the heating of the mixing valve. It is remembered over a restart.
- The failsafe mode of a thermostat applies after 30 minutes without a room temperature, instead of 10.
- Documentation: what decides whether it is summer, how the circulation pump is controlled, and how to use a system where the pump always runs.

## 0.7.0 (2027-01-01)

**The mixing valve control is a beta version.** The tests on a real Shelly and a real mixing valve are not finished. The room thermostats do not depend on it.

### Added

- Beta: control of a mixing valve (shunt) with a 3-point motor, such as the ESBE ARA600 series, through two relays or a cover.
- Heating curve with base temperature, slope, lowest and highest water temperature.
- The desired indoor temperature moves the curve, and an optional indoor sensor corrects it with a selectable priority.
- Thermostats can raise the water temperature by at most 2 °C (adjustable) when a room does not get warm enough. They never lower it.
- Support for rooms with and without thermostats on the same mixing valve.
- Optional control of the circulation pump.
- Installation guide with wiring diagrams for the ESBE ARA600, Shelly 2PM and Shelly Plus Add-on.
- Weekly exercise of floor valves, mixing valve and circulation pump, so that they do not seize in summer.
- Automatic tests on GitHub, also every week with the newest Home Assistant version.
- Beta: failsafe script for the Shelly, which keeps the water temperature when Home Assistant is down. Home Assistant can install, update and remove it.
- Protection against too hot water, sensor and motor faults, with errors under **Settings → Repairs**.

### Changed

- When the integration is added, you first choose between a room thermostat and a mixing valve.

### When you update

- Existing thermostats work as before, with one exception: a valve that has not moved for 7 days is now exercised for a few minutes, also when the thermostat is off. Set *Valve exercise interval* to 0 to avoid it.
- Read the safety requirements in `SECURITY.md` before you let Home Assistant control the water temperature.

## 0.6.0 (2026-12-31)

### Added

- Swedish and Finnish user interface.
- An icon for the integration in Home Assistant.
- Protection of the learning against other heat, such as a stove or strong sunshine. Learning pauses while the room is more than 0.5 °C above the target, and for 3 hours afterwards.
- The learned values are also saved every 30 minutes and when Home Assistant stops.
- Documentation of how other heaters affect the thermostat, and of tests with the outdoor temperature.
- This changelog.

### Fixed

- A restart or power cut during a long warm-up lost everything learned since the valve last moved. Now it costs at most half an hour.
- A stove could make the thermostat learn a wrong model, so that a raised target took many hours longer to reach.

### When you update

- Settings, targets and learned values are kept. Existing entity IDs do not change.
- Press **Reset learning** once in rooms with a stove or a lot of sun, because the old model may be wrong.
- A thermostat that is *added* when Home Assistant uses Swedish or Finnish gets entity IDs in that language.

## 0.5.0 (2026-12-31)

First published version.

- Predictive control that uses the heat stored in the floor, with an integral part, and learns the room.
- Initial hysteresis during the first 12 hours of learning.
- Floor comfort cycles, manual opening and closing with a duration, and adjustable valve travel times.
- Failsafe mode, frozen sensor timeout and insufficient heat warning.
- Protection against impossible temperatures, clock changes, damaged storage and actuators that do not follow.
