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
- **Mixing valve (shunt), beta**: optionally controls the water temperature with a heating curve, like a heat pump does. See [Mixing valve](#mixing-valve-shunt--beta).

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

Then go to **Settings → Devices & services → Add integration** and search for *Smart Floor Heating Thermostat*. Choose *Room thermostat*, and add one for each heating zone. Choose *Mixing valve (shunt), beta* if Home Assistant should also control the water temperature.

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
| Failsafe mode | Valve closed | Valve position when the room temperature has been unavailable for 30 minutes: *Valve closed* or *Valve open*. The time is fixed. It is long enough for short losses of contact and restarts, which hardly matter for a slow floor. |
| Frozen sensor timeout | 6 h | The sensor counts as unavailable when it has not reported anything for this long while the valve has been open. 0 turns it off. |
| Valve exercise interval | 7 days | A valve that has not moved for this long is moved to the other position for a few minutes, so that it does not seize. 0 turns it off. |
| Insufficient heat warning | 48 h | Shows a repair issue when the room needs heat but has not become 0.5 °C warmer in this time. 0 turns it off. |

The travel times are normally in the actuator's data sheet. Thermal actuators often need 3 to 5 minutes.

### Floor comfort and manual control

| Setting | Default | Meaning |
| --- | --- | --- |
| Longest time closed | 240 min | A comfort cycle opens the valve when it has been closed this long. |
| Time fully open | 20 min | Length of a comfort cycle. The opening time is added. |
| Largest excess temperature | 0.5 °C | No comfort cycle runs when the room is more than this above the target. |
| Give away surplus heat in summer | Off | Lets circulating water carry heat to cooler rooms. See [Give away surplus heat in summer](#give-away-surplus-heat-in-summer). |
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
2. **The valve closes after 28 minutes**, although the room is only at 21.2 °C. The prediction has reached 21.7 °C and is approaching the target. From here on, short openings add the heat that is still missing.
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
| `control_reason` | Why the valve is where it is: `heat_demand`, `satisfied`, `comfort_cycle`, `surplus_heat`, `exercise`, `manual_open`, `manual_close`, `off`, `waiting_for_sensor` or `sensor_fault`. |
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

## Mixing valve (shunt) – beta

> [!NOTE]
> **Beta.** The mixing valve control has only been tested in simulations. The tests on a real Shelly and a real mixing valve are not finished, including the failsafe script. Settings and behaviour may still change. Supervise it, and do not use it without a separate overheating protection. The room thermostats do not depend on it.

The mixing valve mixes hot water with return water from the floor. Home Assistant calculates the right water temperature from the outdoor temperature, and turns the valve with a 3-point motor, such as the ESBE ARA600 series, through two relays.

> [!WARNING]
> Too hot water can damage a floor, and a relay can get stuck. **A separate overheating protection that stops the pump or the hot water without Home Assistant is required.** Read [Requirements for safe use](SECURITY.md#requirements-for-safe-use).

### What you need

- A temperature sensor on the supply pipe, *after* the mixing valve, for example a DS18B20 on a Shelly Plus Add-on.
- An outdoor temperature sensor in the shade.
- A 3-point motor and two relay outputs, for example a Shelly 2PM.
- Optional: an indoor temperature sensor, and a circulation pump on a relay.

### The heating curve

![Water temperature as a function of the outdoor temperature for three slopes](docs/images/heating-curve.svg)

```text
water = base + slope × (20 − outdoor) + (1 + slope) × (desired indoor − 20) + indoor correction + boost
```

The result is kept between the lowest and the highest water temperature.

| Outdoor | Water, with base 25 °C, slope 0.5, desired indoor 20 °C and highest 40 °C |
| --- | --- |
| 10 °C | 30 °C |
| 0 °C | 35 °C |
| −20 °C | 40 °C (the curve gives 45) |

- **Desired indoor temperature** moves the whole curve, as on a heat pump. With the slope 0.5, one degree more gives 1.5 °C warmer water.
- **Priority of the indoor sensor** decides how much a real indoor temperature may change the result. At 100 %, a house that is 1 °C too cold gets 5 °C warmer water. The change is never more than 5 °C.
- **How to adjust it:** if the house is too cold only when it is cold outdoors, increase the slope. If it is too cold in mild weather, increase the base temperature. Change a little at a time and wait a day.

### Rooms with and without thermostats

All rooms get the same water, so a single room must not decide the temperature for the others:

| Source | Can raise | Can lower |
| --- | --- | --- |
| Outdoor temperature (the curve) | Yes | Yes |
| Desired indoor temperature | Yes | Yes |
| Indoor sensor | Yes, by at most 5 °C | Yes, by at most 5 °C |
| Thermostats | Yes, by at most 2 °C (adjustable) | **Never** |

The thermostats raise the temperature only when it is needed: when the valve of a room has to be open more than 80 % of the time. The full boost is used at 100 %. It changes slowly, over some hours, and never goes above the highest water temperature. A thermostat takes part when it has finished its first 12 hours of learning. A restart does not start the learning over: at most half an hour is lost, and the time while Home Assistant is stopped does not count. The boost itself starts from 0 after a restart and builds up again within a few hours.

Rooms without a thermostat get a little warmer during a boost. Choose the curve to suit them, and place the indoor sensor in one of those rooms. Use the thermostats for rooms that should be cooler than the curve gives.

### Wiring and installation

[docs/INSTALL-SHUNT.md](docs/INSTALL-SHUNT.md) shows step by step how to connect an ESBE ARA600 to a Shelly 2PM, with the temperature sensors on the Shelly Plus Add-on. It includes wiring diagrams, the settings of the Shelly and **tests to make before Home Assistant controls the valve**.

### Settings of the mixing valve

| Setting | Default | Meaning |
| --- | --- | --- |
| Thermostats supplied by the mixing valve | | Used for the boost below, and to see when water flows if all rooms have a thermostat. |
| Also supplies rooms without a thermostat | On | On: water always flows, so the valve is always adjusted and the pump runs as long as heating is needed. Off: **every** room has a selected thermostat. The valve is then only adjusted, and the pump only runs, while at least one of them heats. |
| Circulation pump | | Optional, see [The circulation pump](#the-circulation-pump). Leave it empty if the pump always runs or is controlled by something else. |
| Heat source is heating | | Optional, see [A heat pump that runs in short periods](#a-heat-pump-that-runs-in-short-periods). |
| Desired indoor temperature | 21 °C | Also a number entity. |
| Slope | 0.5 | Also a number entity. 0.3 to 0.6 is common for floor heating. |
| Base temperature | 25 °C | Also a number entity. |
| Lowest / highest water temperature | 20 / 40 °C | Limits of the curve. |
| Priority of the indoor sensor | 50 % | Only used with an indoor sensor. |
| Largest boost for thermostats | 2 °C | See [Rooms with and without thermostats](#rooms-with-and-without-thermostats). 0 turns it off. |
| Averaging of the outdoor temperature | 2 h | Only for the curve. The house reacts slowly. A longer time suits a heavy house. |
| Heating limit | 17 °C | When the outdoor temperature over 24 hours is higher on average, the valve is closed and the pump stopped. Heating starts again 1 °C below. 40 °C turns it off. See [Summer or heating season](#summer-or-heating-season). |
| Running time | 120 s | From closed to fully open. ESBE ARA651: 60 s, ARA661: 120 s, ARA671: 240 s. |
| Pause between adjustments | 60 s | Increase it if the water temperature swings. |
| Wait after the heat source starts | 3 min | Only used with a sensor for the heat source. |
| Accepted deviation | 0.5 °C | The motor stands still within this distance. |
| Valve and pump exercise interval | 7 days | See [Exercise](#exercise-of-valves-and-pump). 0 turns it off. |
| Failsafe script on the Shelly | Off | Recommended with a Shelly. Home Assistant installs a script that keeps the water temperature if Home Assistant is down. See [Failsafe script](docs/SHELLY-SCRIPT.md). |
| When the supply sensor is unavailable | Close | Close the valve, or keep its position. Applies after 2 minutes. |

### How the valve is controlled

1. At the first start, the valve is closed completely, so that its position is known. This takes a little longer than the running time.
2. The needed movement is calculated from the temperature difference and turned into a motor pulse with the help of the running time.
3. After the pause, the result is measured. The integration learns how much the temperature changes when the valve moves, and adjusts again.

You do not need to check or synchronise the position regularly. The estimate drifts a little over time, because a motor loses some time at each start, but the *measured temperature* decides. If the temperature is wrong although the valve should be at an end, the motor continues a little, and the estimate is corrected. The position is found again automatically after a crash, a motor fault or when a relay has been used by someone else. Press **Calibrate mixing valve** only after you have turned the valve by hand; it closes the valve for a few minutes.

If opening hardly helps, for example while a heat pump makes tap water, the valve waits instead of opening completely. Otherwise, very hot water would reach the floor when the heat returns.

### Entities of the mixing valve

| Entity | Description |
| --- | --- |
| Number: Desired indoor temperature, Curve slope, Curve base temperature | Changes the curve at once. |
| Switch: Heating | Off closes the valve and stops the pump. |
| Button: Calibrate mixing valve | Closes the valve to find its position. Use it after turning the valve by hand. |
| Sensor: Mixing valve status | `regulating`, `waiting_for_flow`, `waiting_for_heat`, `calibrating`, `no_heating_needed`, `exercise`, `too_hot`, `sensor_fault`, `motor_fault` or `off`. |
| Sensor: Target water temperature, Water temperature | Wanted and measured temperature. |
| Sensor: Mixing valve position | Estimated from the running time, not measured. |
| Sensor: Failsafe on the Shelly | Only with the failsafe script: `standby`, `failsafe`, `too_hot`, `heating_off`, `sensor_fault`, `starting` or `no_contact`. |
| Sensor: Outdoor temperature, 24 h average | Decides whether it is [summer](#summer-or-heating-season). |
| Sensor: Average outdoor temperature, Indoor correction, Boost from thermostats | What the calculation uses. |

### Summer or heating season

The **mixing valve** decides, from the outdoor temperature. The calendar, the rooms and the heat pump do not matter.

| Outdoor temperature, average over 24 hours | With the default heating limit of 17 °C |
| --- | --- |
| At or above the limit | **Summer**: the mixing valve closes, and a selected pump stops |
| 1 °C or more below the limit | **Heating season**: the mixing valve follows the curve |
| In between | No change, also after a restart of Home Assistant |

- The moving average over 24 hours is fixed, so that a cool night in summer does not start the heating. The sensor **Outdoor temperature, 24 h average** shows it. It also means that the heating starts about a day after the weather has turned cold. The curve uses its own, shorter average.
- If the outdoor sensor is unavailable, the last average is used. If none is known, 0 °C is used, which means heating season.
- The switch **Heating** has the same effect as summer when it is turned off, whatever the temperature is.
- **Mixing valve status** shows `no_heating_needed` in summer, and `off` when the switch is off.

The selected thermostats are told within 10 seconds. They then do not learn and do not warn about insufficient heat, and may give away surplus heat if that setting is on. A thermostat that has not been selected in the mixing valve knows nothing about summer, and works the same all year.

### A heat pump that runs in short periods

Without a buffer tank, the hot water is gone soon after the heat pump has stopped. The mixing valve would then open more and more, and let through too hot water at the next start. If Home Assistant knows when the heat pump heats, select that sensor as **Heat source is heating**.

The sensor must be on while the heat pump heats the water for the *house*, and off while it makes tap water. It can be a `binary_sensor`, a `switch` or an `input_boolean`.

| Heat pump | Mixing valve |
| --- | --- |
| Stops | Keeps its position. It only closes if the water is above the highest temperature. |
| Starts | Waits 3 minutes before it adjusts. **This does not delay the heat**, because the valve is already in the position that was right last time. |
| Has been off for 20 minutes | Closes as a test. If the water gets colder, the water from other circuits was warmer than the floor: the valve opens again, and the test is not repeated for 6 hours. Otherwise it stays closed until the heat pump starts, and then returns to its old position. |
| The sensor is unavailable | Works as without a sensor |

The test matters if another circuit on the same heat pump, for example radiators in cool rooms, keeps circulating. Its water can be colder than the floor and would cool it.

**Mixing valve status** shows `waiting_for_heat` while the heat pump is off. If your heat pump often runs for less than 15 minutes, set *Wait after the heat source starts* to 2 minutes. The water may then become slightly too hot now and then.

In simulations, the largest excess temperature went from 5 to 1 °C. On average, the water is a little cooler than before, because the valve no longer opens to make up for a stopped heat pump. Increase the base temperature of the curve slightly if the rooms get too cold.

### The circulation pump

The integration only controls the pump if you select it in the settings. It needs a relay of its own.

| Situation | A selected pump |
| --- | --- |
| Heating season, and *Also supplies rooms without a thermostat* is on | Runs all the time |
| Heating season, and that setting is off | Runs while a selected thermostat heats, and 2 minutes longer |
| The average outdoor temperature reaches the heating limit | Stops, and starts again 1 °C below the limit |
| **Heating** is turned off | Stops within 2 minutes |
| The water is more than 5 °C above the highest temperature | Stops at once, and starts again when the water is down at the highest temperature |
| It has stood still for a week and no heat is needed | Runs for 1 minute |
| The supply sensor is unavailable | Is not affected, and cannot be stopped because of hot water |
| Home Assistant is down | Stays on or off as it was. The failsafe script does not control it. |

If someone else switches a selected pump, it is set back within about a minute.

#### A pump that always runs

Some systems also circulate the water in summer, for example to move surplus heat from a warm upper floor to a cool basement. **Leave the pump setting empty** in such a system, otherwise the pump stops at the heating limit. Then:

- Above the heating limit, the mixing valve is closed. The water circulates between the floors without new heat.
- Floor valves with a thermostat close in warm rooms, so no heat is collected there. Turn on **Give away surplus heat in summer** for the thermostats in rooms with surplus heat, see below.
- A thermostat in the cool room works as usual: it opens the valve when the room needs heat.
- The weekly exercise of the mixing valve opens it about 20 % for up to half a minute, and then closes it. With a running pump, a little hot water enters the floor if the heat source is warm. Set the exercise interval of the mixing valve to 0 to avoid it.
- The integration cannot stop the pump if the water gets too hot. The separate limit thermostat must do that.

#### Give away surplus heat in summer

With this setting, a warm room keeps its valve open when the mixing valve gives no heat. The circulating water then carries heat from that room to cooler rooms.

You need:

1. a mixing valve in this integration, with the thermostat selected under *Thermostats supplied by the mixing valve*,
2. a pump that always runs, and therefore an **empty** pump setting, and
3. the setting **Give away surplus heat in summer** turned on in the thermostat of each warm room. It is off by default.

| Condition | Value |
| --- | --- |
| Starts when the room is | At least 1 °C above its target |
| Stops when the room is | Less than 0.5 °C above its target, so the room never gets too cold |
| The mixing valve | Is closed, because it is [summer](#summer-or-heating-season) or because **Heating** is off |
| The circulating water | At most 2 °C warmer than the room (3 °C once started) |
| The thermostat | Must be in the mode *heat*, also in summer. When it is off, the valve stays closed. |

The valve closes by itself when the heating starts, and also if the mixing valve has not been heard for 5 minutes. You do not need to remember anything in autumn. `control_reason` shows `surplus_heat` meanwhile.

The target of the warm room decides how much heat it gives away. A lower target in summer gives more heat to the other rooms. A thermostat in a cool room needs no setting: it opens its valve when the room is below its target.

In a simulated house with a sunny upper floor and a cool basement, the basement was 20.5 °C instead of 14.9 °C after three days, and the upper floor 22.1 °C instead of 27.8 °C. The simulation is simplified, so your house will give other numbers.

While the mixing valve gives no heat, its thermostats do not learn and do not warn about insufficient heat. Otherwise, a cool room would learn that its floor gives no heat.

### If something fails

| Event | What happens |
| --- | --- |
| The outdoor sensor is unavailable | The last average is used. 0 °C is used if none is known. |
| The indoor sensor is unavailable | Only the curve is used. |
| The supply sensor is unavailable or frozen | The valve closes, or keeps its position. |
| More than 2 °C too hot | The valve is closed completely. At 5 °C the pump is stopped, if it is selected. |
| Still too hot with a closed valve | An error appears under **Settings → Repairs** after 10 minutes. |
| The relays do not respond | An error appears under **Settings → Repairs**. |
| Home Assistant stops or the integration is reloaded | The motor is stopped and the position is remembered. After a crash, the position is found again. |
| Home Assistant is down for a long time | The valve stays where it is. With the [failsafe script](docs/SHELLY-SCRIPT.md), the Shelly keeps the last water temperature. |

## Exercise of valves and pump

Valves and pumps that stand still all summer can seize. Once a week, the integration moves what has not been used:

| What | How | When |
| --- | --- | --- |
| Floor valve of a thermostat | Opens fully for 1 minute, or closes if it has been open all week. The travel time is added. | Also when the thermostat is off, but not during manual control |
| Circulation pump of a mixing valve | Runs for 1 minute | When no heat is needed. Only if the pump is selected in the settings. |
| Mixing valve | Opens about 20 % and closes again | When no heat is needed, after the pump has stopped |

Normal use counts as exercise, so nothing extra happens in winter. The week continues over a restart. The mixing valve and the pump are not exercised while the water is above its highest temperature. `control_reason` and **Mixing valve status** show `exercise` meanwhile.

If the heat source is warm in summer, a little warm water can enter the floor while a floor valve is open.

## Good to know

- **Sensor failure:** if the temperature is unavailable for 30 minutes, the valve moves to the position chosen as *Failsafe mode* until the sensor is back. Until then, it is controlled with the last known temperature. Turning the thermostat off and manual control still work. Impossible values, such as -127 °C from a disconnected sensor, count as unavailable. So does a sensor that has been silent for the *Frozen sensor timeout* while the valve was open. Increase the timeout, or turn it off, if your sensor only reports when the value changes.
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
| The room is too cold for many hours, but the valve only opens now and then | The learned model is wrong. See if **Floor time constant** is several hours although the room reacts fast, and press **Reset learning**. Version 0.7.0 and older could learn this from a sensor that flickers between two values. |
| The valve moves very often | That is how the temperature is kept even. Increase the minimum cycle time if the actuator is noisy or its relay wears out. |
| The valve is open although the room is warm | See `control_reason`. It is probably a comfort cycle or manual control. |
| Learning progress does not increase | The thermostat must be on, and the sensor and all actuators must be available. Learning also pauses when the room is more than 0.5 °C too warm, and while the mixing valve gives no heat. |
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
