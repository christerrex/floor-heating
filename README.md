<img src="custom_components/smart_floor_heating/brand/icon.png" alt="Heat rising from a floor heating pipe" width="96">

# Smart Floor Heating Thermostat

A Home Assistant integration that turns a room temperature sensor and one or more valve actuators into a thermostat made for **water-based (hydronic) floor heating**.

Floor heating is slow. The floor keeps heating the room long after the valve has closed. This thermostat keeps track of the heat stored in the floor and predicts where the temperature will end up, so it can close the valve *before* the room gets too warm.

The goal is a temperature that stays as even as possible at the target. The number of valve movements is not minimised.

- **Predicts**: after you raise the target, the valve closes early and lets the stored heat do the rest.
- **Finds the balance**: an integral part continuously finds the valve opening that keeps the temperature constant, also when the weather changes.
- **Learns the room**: how fast the temperature rises and falls, and how slow the floor is.
- **Keeps the floor from feeling cold**: opens the valve at intervals even when the room is warm enough.
- **Knows the valve travel time**: you enter the time for full opening and full closing.
- **Manual control**: open or close the valve for a set time, or until you resume automatic control.

Everything runs locally. The user interface is available in English, Swedish and Finnish.

## Requirements

- Home Assistant 2026.1 or later. The tests are run on 2026.1.2 and 2026.10.4.
- A temperature sensor in the room.
- An actuator that Home Assistant can control as a `switch`, `valve` or `input_boolean`. A zone can have several; they move together.

> [!IMPORTANT]
> This integration controls the room temperature. It does not measure or limit the floor or water temperature. Keep the mixing valve and the overheating protection of your heating system in place, and follow the limits of your floor covering. Read [Requirements for safe use](SECURITY.md#requirements-for-safe-use) first.

## Installation

**Manually:** copy `custom_components/smart_floor_heating` to the `custom_components` folder in your Home Assistant configuration folder, then restart Home Assistant.

**With HACS:** once the project is published on GitHub, add `https://github.com/christerrex/floor-heating` as a custom repository of the type *Integration*, install it and restart Home Assistant.

Then go to **Settings → Devices & services → Add integration** and search for *Smart Floor Heating Thermostat*. Add it once for each heating zone.

Home Assistant shows the icon of the integration if the version supports icons that are included in custom integrations. 2026.10 does, 2026.1 does not.

## Settings

All settings can be changed later with **Configure**. What has been learned is kept. Temperatures in the settings are in °C, also when Home Assistant shows °F.

### Sensor and valves

| Setting | Meaning |
| --- | --- |
| Room temperature sensor | The temperature to control. |
| Valve actuators | All actuators of the zone. An actuator can only belong to one thermostat. |
| Normally open actuators | Turn on if the valve *closes* when the actuator is switched on. |

### Temperature control

| Setting | Default | Meaning |
| --- | --- | --- |
| Initial target temperature | 21 °C | Used until you set a target on the thermostat. |
| Lowest / highest selectable temperature | 5 / 30 °C | Limits of the target. |
| Time to open fully | 180 s | From switching the actuator until the valve is fully open. |
| Time to close fully | 180 s | From switching the actuator until the valve is fully closed. |
| Minimum cycle time | 3 min | Shortest time fully open or fully closed before heat demand moves the valve again. Shorter gives a more even temperature, longer gives fewer valve movements. |
| Initial hysteresis | 0.3 °C | Accepted deviation on *each side* of the target during the first hours, and when predictive control is turned off. |
| Failsafe mode | Valve closed | Valve position when the room temperature has been unavailable for 10 minutes: *Valve closed* or *Valve open*. |
| Frozen sensor timeout | 6 h | The sensor counts as unavailable when it has not reported anything for this long while the valve has been open. 0 turns it off. |
| Insufficient heat warning | 48 h | Shows a repair issue when the room needs heat but has not become 0.5 °C warmer in this time. 0 turns it off. |

The travel times are normally in the actuator's data sheet. Thermal actuators often need 3 to 5 minutes.

### Floor comfort and manual control

| Setting | Default | Meaning |
| --- | --- | --- |
| Longest time closed | 240 min | A comfort cycle opens the valve when it has been closed this long. |
| Time fully open | 20 min | Length of a comfort cycle. The opening time is added. |
| Largest excess temperature | 0.5 °C | No comfort cycle runs when the room is more than this above the target. |
| Duration of the manual buttons | 30 min | How long the buttons hold the valve. The travel time is added. |

## The floor comfort cycle

When the room is warm from sunshine or a fireplace, a normal thermostat can keep the valve closed all day and the floor turns cold. The comfort cycle opens the valve for a while when it has been closed too long. It is on by default; use the **Floor comfort cycle** switch to turn it off, for example in summer.

A cycle ends early if the room exceeds the excess limit. It never runs when the thermostat is off, during manual control or when the room temperature is unknown.

**Comfort cycles add heat.** In simulations in mild weather, the cycles alone heated the room, up to almost 1 °C above the target. If the room gets too warm, use a longer interval, a shorter opening time or a lower excess limit. When the room needs heat, the valve already opens often and no comfort cycles are needed.

## How the control works

**The first 12 hours** the thermostat uses your initial hysteresis. It already closes early if the heat in the floor is expected to be enough.

**After that** the valve is modulated. The thermostat calculates how large a part of the time the valve must be open, and spreads it over many short openings. Expect the valve to move often, up to every few minutes. The calculation uses:

1. **The predicted temperature**: the room temperature plus the effect of the heat that is stored in the floor. This is what closes the valve early when the target has been raised.
2. **The balance opening**: the opening that replaces exactly the heat that the room loses. This is the integral part. It is corrected only when the room does not behave as predicted, so it does not build up while the room is heating towards a new target.

The model learns continuously, also from comfort cycles and manual openings. It does not learn when the thermostat is off, the sensor is missing or an actuator does not follow. Sudden changes, such as an open window, have limited influence. Learning also pauses while something else heats the room, see [Other heat in the room](#other-heat-in-the-room).

After you raise the target, a slow floor gets close within some hours and takes the last few tenths carefully instead of overshooting. Sunshine, cooking or a fireplace can still heat the room above the target, because the thermostat can only close the valve.

### When the target is raised

![Room temperature, predicted temperature and valve openings when the target is raised from 21 to 22 °C](docs/images/raised-target.svg)

1. **The target is raised.** The valve opens at once and stays open. The room hardly reacts at first, but the *predicted* temperature rises quickly, because heat is being stored in the floor.
2. **The valve closes after 24 minutes**, although the room is only at 21.2 °C. The prediction has reached 21.6 °C and is approaching the target. From here on, short openings add the heat that is still missing.
3. **The room arrives after about 2 hours**, at 21.9 °C, mostly with heat that was already in the floor. It levels out just below 22 °C instead of passing it.

### Compared with a fixed hysteresis

![The same change with predictive control and with a fixed hysteresis](docs/images/comparison.svg)

With a fixed hysteresis, the valve stays open until the room itself is warm enough. By then the floor holds too much heat, and the room continues to 22.7 °C, 0.7 °C above the target. It then swings around the target. The two curves start at different temperatures because the fixed hysteresis was already swinging before the change.

### When the target is steady

![Room temperature and valve openings during 12 hours with a steady target of 21 °C](docs/images/steady-target.svg)

The valve opens briefly about twice an hour, in total about a fifth of the time. The room stays within 0.1 °C of the target. The slow drift comes from the changing outdoor temperature, which the balance opening follows.

### What to expect

| Situation | Valve | Room temperature |
| --- | --- | --- |
| Steady target | Short openings, evenly spread | Within about 0.1 °C of the target |
| Target raised | One long opening, closed early, then short openings | Rises to the target over some hours, with little or no overshoot |
| Target lowered | Closed until the prediction approaches the new target | Falls slowly; the floor must cool down first |
| Colder outdoors | Longer or more frequent openings | A small, temporary dip |
| Sunshine or a fireplace | Closed, apart from comfort cycles | Can rise above the target |
| Comfort cycle in a warm room | Open for 20 minutes after 4 hours closed | Rises a little, see [the floor comfort cycle](#the-floor-comfort-cycle) |

The charts come from simulations with the real control code, see [Simulation results](docs/DESIGN.md#simulation-results). Your room will behave somewhat differently. To see the same curves for your own room, add the climate entity and the sensors **Predicted temperature** and **Valve state** to a history graph card.

### Other heat in the room

The thermostat does not need to know about other heaters, but they affect it:

| Other heat | What happens |
| --- | --- |
| Constant heat, or a heater set to the same or a lower temperature | The room stays close to the target. The balance opening adapts. |
| A heater set to a *higher* temperature than the floor heating | The heater takes over, the valve is almost always closed and **the floor gets cold**, apart from comfort cycles. Set the heater lower than the floor heating. |
| A stove, or strong sunshine | The valve closes, but the room can still get too warm. Expect a small dip, about 0.3 °C, when the stove has gone out. |

So that the heat from a stove is not mistaken for heat from the floor, learning pauses when the room is more than 0.5 °C above the target, and for 3 hours afterwards. The control itself continues. A lowered target does not cause a pause.

If the thermostat learned with a version before 0.6 in a room with a stove, press **Reset learning** once.

### Turning it off

Turn off the **Predictive control** switch to use only the initial hysteresis. Press **Reset learning** after changing the floor, the actuators or the sensor.

[docs/DESIGN.md](docs/DESIGN.md) has the model, the control rules and simulation results.

## Entities

The names below are the English ones. Home Assistant shows them in your language, and also uses the language of the system for the entity IDs of a newly added thermostat. The entity IDs of existing thermostats do not change.

| Entity | Description |
| --- | --- |
| Climate | The thermostat, with the modes *heat* and *off*. |
| Button: Open valve, Close valve | Holds the valve for the set duration. |
| Button: Resume automatic control | Ends manual control. |
| Button: Reset learning | Forgets everything learned. |
| Switch: Floor comfort cycle | Turns comfort cycles on or off. |
| Switch: Predictive control | Turns prediction and learning on or off. |
| Sensor: Valve state, Valve position | Estimated from the travel times, not measured. |
| Sensor: Requested opening | The average valve opening the control aims at. Unknown while hysteresis is used. |
| Sensor: Predicted temperature | Where the room settles with the heat that is already in the floor. |
| Sensor: Heat stored in floor | Estimated: 0 % is an unheated floor, 100 % a floor heated for a long time. |
| Sensor: Balance opening | The integral part. It can be negative when something else heats the room. |
| Sensor: Learning progress | How much of the first 12 hours has passed. |
| Sensor: Heating rate, Cooling rate | Change in °C per hour with a fully heated and an unheated floor, in the current weather. |
| Sensor: Floor time constant | How slowly the floor heats up and cools down. |

The climate entity also has these attributes:

| Attribute | Description |
| --- | --- |
| `control_reason` | Why the valve is where it is: `heat_demand`, `satisfied`, `comfort_cycle`, `manual_open`, `manual_close`, `off`, `waiting_for_sensor` or `sensor_fault`. |
| `control_method` | `hysteresis` or `predictive`. |
| `manual_until`, `comfort_cycle_until` | When the current manual command or comfort cycle ends. |

## Actions

| Action | Data | Description |
| --- | --- | --- |
| `smart_floor_heating.open_valve` | `duration` (optional) | Holds the valve open. |
| `smart_floor_heating.close_valve` | `duration` (optional) | Holds the valve closed. |
| `smart_floor_heating.resume_automatic` | | Ends manual control. |
| `smart_floor_heating.reset_learning` | | Forgets everything learned. |

The travel time is added to `duration`. Without a duration, the valve is held until you resume automatic control or turn the thermostat off.

> [!WARNING]
> Manual opening ignores the room temperature. Set a duration unless you really want to heat without a limit.

Example: a warm bathroom floor on weekday mornings.

```yaml
automation:
  - alias: "Warm bathroom floor in the morning"
    triggers:
      - trigger: time
        at: "05:30:00"
    conditions:
      - condition: time
        weekday: [mon, tue, wed, thu, fri]
    actions:
      - action: smart_floor_heating.open_valve
        target:
          entity_id: climate.bathroom
        data:
          duration: "00:45:00"
```

## Good to know

- **Sensor failure:** if the temperature is unavailable for 10 minutes, the valve moves to the position chosen as *Failsafe mode* until the sensor is back. Until then, it is controlled with the last known temperature. Turning the thermostat off and manual control still work. Impossible values, such as -127 °C from a disconnected sensor, count as unavailable. So does a sensor that has been silent for the *Frozen sensor timeout* while the valve was open. Increase the timeout, or turn it off, if your sensor only reports when the value changes.
- **Slow heating:** the first heating of a cold house can take days or weeks. The valve then stays open and the control adapts; nothing needs to be changed. If the room stops getting warmer before it is close to the target, a warning appears under **Settings → Repairs**. It disappears when the room gets warmer.
- **Restart:** target, mode, manual control and learned values are kept. They are saved when something changes, at least every 30 minutes and when Home Assistant stops, so a power cut costs at most half an hour of learning. The control works at once after a restart, and learning continues after about an hour of new measurements. A comfort cycle in progress ends. When Home Assistant is stopped, the actuators stay as they are.
- **Actuators:** an actuator that is not in the commanded position is commanded again, normally within 30 seconds. If it does not follow, the attempts become less frequent and the log warns. Use the thermostat for manual control, not the actuator's own switch.
- **Removal:** removing a thermostat closes its valves and deletes what it has learned.

> [!WARNING]
> With the failsafe mode *Valve open*, the floor is heated without a limit for as long as the sensor is unavailable. It protects against a cold house and frozen pipes, but use it only if the heating system limits the water temperature to what your floor tolerates.

See [SECURITY.md](SECURITY.md) for the assessment of safety, security, modules and resource use.

## Troubleshooting

| Problem | What to check |
| --- | --- |
| The valve does not open although the room is below the target | Compare **Predicted temperature** with the target: the heat in the floor may be enough. |
| The room never reaches the target, and **Balance opening** stays near 100 % | The floor does not give enough heat. Check that the actuators open, the water flow and the supply temperature. |
| The heating stops for a while although the room is cold, and `control_reason` is `sensor_fault` | The sensor is unavailable or silent. If it only reports changes, increase the *Frozen sensor timeout*. |
| The valve moves very often | That is how the temperature is kept even. Increase the minimum cycle time if the actuator is noisy or its relay wears out. |
| The valve is open although the room is warm | See `control_reason`. It is probably a comfort cycle or manual control. |
| Learning progress does not increase | The thermostat must be on, and the sensor and all actuators must be available. Learning also pauses when the room is more than 0.5 °C too warm. |
| The valve works backwards | Change *Normally open actuators*. |

For a detailed log:

```yaml
logger:
  logs:
    custom_components.smart_floor_heating: debug
```

## Changes

See [CHANGELOG.md](CHANGELOG.md).

## Development

To run every check on the oldest supported and the latest Home Assistant version (needs [uv](https://docs.astral.sh/uv/) and git):

```bash
scripts/check.sh
```

To run only the tests on the latest version, with Python 3.14:

```bash
python3 -m venv .venv
.venv/bin/pip install -r requirements_test.txt
.venv/bin/pytest
```

## License

[MIT](LICENSE) © 2026 Christer Rex
