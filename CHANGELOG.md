# Changelog

The versions follow [semantic versioning](https://semver.org/). Before 1.0, a new minor version can change how the thermostat behaves.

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
