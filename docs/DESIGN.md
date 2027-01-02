# Design

## Goals and decisions

| Goal | Decision |
| --- | --- |
| Thermostat for hydronic floor heating | A climate entity that switches valve actuators on and off. |
| As even a temperature as possible | Predict with the heat stored in the floor and modulate the valve. Valve movements are not minimised. |
| Learn how fast the temperature changes | Fit a thermal model to the measurements all the time. |
| Hysteresis that adapts from an initial value | Use the initial value for 12 hours, then replace hysteresis with modulation. |
| Floor must not feel cold in a warm room | A comfort cycle limits how long the valve stays closed. |
| Open or close for a time | Manual commands with an optional duration. |
| Use the full opening and closing time | Used for the estimated position, minimum cycle and all durations. |

## Structure

| File | Responsibility |
| --- | --- |
| `predictor.py` | Thermal model, learning and the heat demand. No Home Assistant dependency. |
| `valve.py` | Estimated valve position. No Home Assistant dependency. |
| `controller.py` | Control rules, timers, actuator commands and storage for one zone. |
| `climate.py`, `sensor.py`, `switch.py`, `button.py` | Entities that show and command the controller. |
| `mixing.py` | Heating curve, and control of the mixing valve. No Home Assistant dependency. |
| `shunt_controller.py` | One mixing valve: sensors, flow, motor pulses, pump, faults and storage. |
| `shelly_failsafe.py` | Installs the failsafe script on a Shelly and sends it signs of life. |
| `shelly/shunt_failsafe.js` | The script itself. |
| `number.py` | The heating curve as entities. |
| `readings.py` | Reading of temperature sensors. |
| `config_flow.py` | Setup and options, for a thermostat or a mixing valve. |

The controller is evaluated when the temperature changes, on user commands, when a timed event is due and every 30 seconds. A sensor may cause five evaluations in a row and then one per 10 seconds.

## Control rules

The first matching rule decides the valve position:

1. A manual command is active: as commanded.
2. The valve has not moved for the exercise interval: the other position for the travel time and 1 minute.
3. The thermostat is off: closed.
4. The temperature has been unavailable for 30 minutes: the failsafe mode, closed (default) or open.
5. No temperature has been received yet: unchanged.
6. There is heat demand: open.
7. The room gives away surplus heat: open.
8. A comfort cycle is active: open.
9. Otherwise: closed.

Heat demand can only move the valve when the valve has been in its position for the travel time plus the minimum cycle time. User commands skip that wait.

A comfort cycle starts when the valve has been closed for the interval and lasts for the opening time plus the open time. If heat demand starts meanwhile, the valve simply stays open.

## Model

`S` is the heat in the floor, from 0 (unheated) to 1 (heated for a long time), `T` the room temperature and `u` the estimated valve position:

```text
dS/dt = (u - S) / tau
dT/dt = gain * (S - balance)
```

`balance` is the opening that keeps the temperature constant. If the valve gives exactly this from now on, the room settles at

```text
T_predicted = T + gain * tau * (S - balance)
```

The last term is the heat still to come from the floor. It is large after a long heating and is what makes the valve close early.

## Control

```text
duty = balance + (target - T_predicted) / (gain * response)      limited to 0..1
response = tau / 2, but at least 0.5 h and at most 1 h
```

`T_predicted` changes at the rate `gain * (u - balance)`, so it approaches the target without oscillating as long as the model is reasonable.

The valve can only be open or closed. The difference between the duty and the estimated valve position is summed up, and the valve moves when it is owed, or has given too much, a quarter of the shortest valve phase. Travel times are therefore compensated for.

During the first 12 hours of measurements, the valve opens at `target - hysteresis`. It closes when `T_predicted` reaches the target or `T` reaches `target + hysteresis`. Default model values are used until better ones are learned.

## Integral part

The model predicts the temperature continuously. When the measured temperature differs, the estimate and `balance` are corrected (a Luenberger observer with a time constant of 1 h). At rest the temperature is constant only if `S = balance`, and then `duty = balance` only if `T = target`. So there is no lasting offset, even if `tau` and `gain` are wrong.

An ordinary integral would grow while the room heats towards a raised target, and cause the overshoot it should prevent. This one only reacts to what the model did not expect. The influence of a single deviation is limited to 0.3 °C.

## Protection against faults

The rules for faulty sensors, actuators, clocks and stored data are listed in [SECURITY.md](../SECURITY.md#physical-safety). The limits are settings or constants in `const.py`.

The warning for insufficient heat remembers the time and temperature when the heating started. If the room gets 0.5 °C warmer, both are renewed. The warning is shown when they are older than the warning time, and removed when there is progress, the room is within 0.5 °C of the target, there is no heat demand or the valve is controlled manually.

## Mixing valve

A mixing valve is a separate config entry, because it normally supplies several rooms. Each part works without the other.

Two things come from the thermostats. Their `hvac_action` tells whether water flows, unless there are also rooms without a thermostat. The largest requested opening `d` gives a boost:

```text
boost -> max_boost * max(0, d - 0.8) / 0.2      with a time constant of 1 h
```

More heat lowers the requested opening, so the boost settles by itself between 80 and 100 %. It is never negative: a room that needs little heat closes its own valve, and must not make other rooms on the same water colder.

The curve is described in the [README](../README.md#the-heating-curve). The desired indoor temperature is multiplied by `1 + slope`: the water must be warmer by the same amount, and the house also loses more heat.

The motor can only be told to open or close for a time. The control waits until the water has settled after the last pulse, and then calculates

```text
step  = 0.5 * (target - water) / gain        at most 20 % of the travel
pulse = step * running time                  1 to 30 seconds
```

`gain` is the temperature change for the full travel. It starts at 30 °C and is learned from every step of at least 2 %. Half of the calculated correction is made at a time, so that a wrong gain does not cause oscillation. Above the highest temperature, the whole correction is made and the pause is 15 seconds.

The position is the sum of all pulses. At the ends, the motor runs 10 % too far to be sure that they are reached, which is harmless because the motor has limit switches. After a fault or a crash the position is unknown, and the valve is closed completely.

Between the ends, the estimate drifts, because the motor loses a little time at each start. Therefore an estimated end is never trusted against the temperature: if the temperature is still wrong there, the motor goes on for 10 % of the running time every 5 minutes, or after every pause if the water is too hot. If that changes the temperature by at least 1 °C, the end was not reached, and the estimate is moved 30 % away from it.

In a simulation of 20 days, a motor that lost 1 s at each opening and 0.2 s at each closing had water more than 2 °C wrong for 61 % of the time without this correction, and 0.2 % with it.

Three openings in a row with less than a quarter of the expected effect mean that there is no hot water. The valve then waits for a rise of 1 °C, or 15 minutes for another attempt.

In simulations with running times of 60 to 240 seconds, hot water of 45 to 70 °C and linear and quadratic valves, the water stays within 1 °C of the target after at most an hour. Full priority for the indoor sensor does not cause oscillation in any of the four simulated houses.

### Heat source that runs in short periods

With a sensor for the heat source, `HeatSourceControl` stands between the mixing valve and its normal control. Nothing is opened or learned while the source is off, or during the wait after its start. After 20 minutes off, the valve is closed as a test, because only the supply temperature is known and not the temperature of the return water or of other circuits.

The simulation has a hot side without a tank, which is heated to 42 °C and falls to the temperature of another circuit within some minutes. The target is 33 °C and the return 26 °C. Average of running times of 60, 120 and 240 seconds:

| Heat pump, minutes on and off | Other circuit | Largest excess | Heat to the floor | Motor, seconds per hour |
| --- | --- | --- | --- | --- |
| 40–90 on, 10–15 off | 28 °C | 2.3 → 1.0 °C | 7.0 → 7.0 °C | 41 → 13 |
| 15–25 on, 20–40 off | 28 °C | 5.1 → 1.0 °C | 4.9 → 4.3 °C | 138 → 39 |
| 15–25 on, 20–40 off | 22 °C | 5.5 → 1.0 °C | 3.2 → 3.2 °C | 172 → 185 |
| 12–18 on, 90–180 off | 28 °C | 5.2 → 1.0 °C | 2.9 → 1.9 °C | 152 → 35 |
| 12–18 on, 90–180 off | 22 °C | 5.5 → 1.0 °C | −1.7 → 0.9 °C | 141 → 71 |

Heat to the floor is the average of the supply temperature minus the return temperature. It is negative when the floor is cooled. A wait of 5 minutes gives an excess of 0.3 to 0.9 °C, but slightly less heat. A temperature sensor on the hot side was also tried and was not better than the on/off sensor.

While the valve is kept closed, the thermostats are told that the water is not heated.

### Unheated water

Every 10 seconds, the mixing valve tells its thermostats whether the water is heated, whether it circulates without heat, and its temperature (`set_supply`). Circulation without heat is assumed only when the valve is surely closed and no pump is selected, because a selected pump stops in summer.

For a thermostat with unheated water:

- the model counts the valve as closed, and does not learn. Otherwise `gain` would fall towards zero during the summer,
- the warning for insufficient heat and the frozen sensor check are off, and
- the room may give away surplus heat.

The information expires after 5 minutes. A thermostat that hears nothing assumes that the water is hot, which is the safe assumption for an open valve.

### Exercise

The times when the pump and the valve last ran are stored as real times, because weeks can pass with restarts in between. All other times of the mixing valve are monotonic. The pump runs first, and the valve opens only when the pump stands still, so that no hot water is pumped into the floor. The opening is a single pulse of 20 % of the travel, at most 30 seconds. The normal control then closes the valve, with the usual overrun, which also confirms its position.

### Failsafe script

The script on the Shelly and Home Assistant must never control the motor at the same time. Home Assistant calls `beat(target, heating, fallback)` in the script once per minute. Without a call for 10 minutes, the script takes over. That is longer than a restart of Home Assistant.

The script is built from `shunt_failsafe.js`: the settings are filled in, the comments are removed, and a fingerprint of the result is stored in `BUILD`. Home Assistant reads `BUILD` at start and only writes the script when it differs, at most every 30 minutes, to spare the flash memory.

The script uses the same calculation as `mixing.py`, but more carefully: a fixed `gain` of 40 °C, pulses of at most 20 seconds and an accepted deviation of 0.7 °C. It does not estimate the position. The pulse length is given to the Shelly with the command, so that the Shelly itself ends the pulse.

## Storage

The state and the learned model of each zone are saved 10 seconds after a valve movement or a user command, after 30 minutes without either, and when Home Assistant stops. After a restart, the model calculates how the floor has cooled down or heated up meanwhile, with the stored valve position. The time without measurements does not count as learning.

## Learning

Ten time constants from 0.25 to 9 h are followed in parallel. Every half hour, the temperature change during the last hour is compared with the average floor heat for each of them, with linear regression. The slope is `gain`. Old windows slowly lose weight. The time constant with the smallest error is used, if it is clearly better than the current one: by at least 10 %, and by 12 times the noise. At least 6 windows are needed.

Windows with a change of more than 3 °C, or with a floor heat close to the average, are not used. The latter keeps the model from drifting while the temperature is steady.

### What a real room taught us

In version 0.7.0, a few noisy windows were enough to change the time constant. In the first room that a user measured, the floor was weak (about 0.18 °C per hour between closed and open) and the sensor flickered between two steps. The time constant was set to 6 and then 9 hours within the first day. The control then waited for heat that the floor did not have, and the room fell 0.7 °C during a night before the valve was opened fully.

With the limits above, the same room falls 0.05 °C in a simulation, from the second night. The first night is partly spent with the initial hysteresis, and with a model that has seen little. `test_weak_floor_in_a_real_room` repeats it.

### Heat from something else

Heat from a stove or the sun would be credited to the floor, and give a wrong `gain` and `tau`. Learning therefore pauses while the room is more than 0.5 °C above the target, and for 3 hours afterwards, because the heat lingers. The balance is still corrected.

After the target has been lowered, the room is also too warm, but because of the floor. That cooling is valuable to learn from. The old target therefore applies in the comparison until the room has cooled down to the new one.

## Simulation results

`tests/test_predictor.py` simulates four rooms with different floors, weather that swings 3 °C up and down each day, and a sensor with a resolution of 0.1 °C. The table compares the initial hysteresis of 0.3 °C with predictive control.

| Floor | Outdoor | RMS deviation, steady target | Overshoot, target +1 °C | Overshoot, target +2 °C |
| --- | --- | --- | --- | --- |
| standard | 0 °C | 0.44 → 0.04 °C | 0.70 → 0.07 °C | 0.87 → 0.07 °C |
| standard | 8 °C | 0.56 → 0.04 °C | 1.02 → 0.07 °C | 1.13 → 0.08 °C |
| standard | 0 °C, sunny days, noisy sensor | 0.39 → 0.05 °C | 0.70 → 0.18 °C | 0.92 → 0.17 °C |
| heavy | 0 °C | 0.43 → 0.05 °C | 0.91 → 0.08 °C | 0.98 → 0.08 °C |
| heavy | 8 °C | 0.51 → 0.05 °C | 1.17 → 0.09 °C | 1.14 → 0.09 °C |
| heavy | 0 °C, sunny days, noisy sensor | 0.39 → 0.10 °C | 1.01 → 0.25 °C | 0.91 → 0.19 °C |
| light | 0 °C | 0.38 → 0.04 °C | 0.62 → 0.08 °C | 0.68 → 0.07 °C |
| light | 8 °C | 0.49 → 0.06 °C | 0.93 → 0.08 °C | 0.97 → 0.07 °C |
| light | 0 °C, sunny days, noisy sensor | 0.36 → 0.04 °C | 0.62 → 0.14 °C | 0.64 → 0.12 °C |
| leaky | 0 °C | 0.39 → 0.04 °C | 0.66 → 0.06 °C | 0.80 → 0.19 °C |
| leaky | 8 °C | 0.55 → 0.05 °C | 0.95 → 0.09 °C | 1.21 → 0.07 °C |
| leaky | 0 °C, sunny days, noisy sensor | 0.37 → 0.04 °C | 0.75 → 0.11 °C | 0.78 → 0.11 °C |
| **Average** | | **0.44 → 0.05 °C** | **0.84 → 0.11 °C** | **0.92 → 0.11 °C** |

With a minimum cycle time of 10 instead of 3 minutes, the averages are 0.07, 0.15, 0.15 °C.

### Other heat

A stove burns for 5 hours every evening for 8 days. Three days after the last fire, the target is raised by 1 °C. The table shows the average of the four floors, and the worst in brackets.

| Stove | Learning protection | RMS deviation after the last fire | Time to 0.2 °C below the raised target |
| --- | --- | --- | --- |
| 1 °C per hour | No | 0.05 (0.10) °C | 2.8 (8.3) h |
| 1 °C per hour | Yes | 0.04 (0.05) °C | 1.5 (3.1) h |
| 2.5 °C per hour | No | 0.11 (0.15) °C | 10.2 (21.3) h |
| 2.5 °C per hour | Yes | 0.05 (0.06) °C | 1.5 (3.0) h |

Without protection, the time constant of the heavy floor was learned as 6 hours instead of 1.5. `test_stove_does_not_spoil_the_learning` repeats this experiment.

### Outdoor temperature: tested, but not used

A prototype changed the balance as soon as the outdoor temperature changed. It was tested in the same floors, in houses with and without slow walls:

| Weather | RMS deviation without | RMS deviation with |
| --- | --- | --- |
| Swings 3 °C up and down each day | 0.04 °C | 0.03 °C |
| Swings 9 °C up and down each day | 0.04 to 0.07 °C | 0.04 to 0.07 °C |
| 15 °C colder within 4 hours | 0.05 to 0.07 °C | 0.05 to 0.06 °C |

- The integral part already follows the weather. The clearest gain was in a sudden cold spell without slow walls: the largest dip went from 0.30 to 0.17 °C.
- An outdoor sensor in the sun made it worse in one case, from 0.04 to 0.06 °C. A perfect forecast for the next 2 hours did not help further.
- If it is added later, it should be optional, react only to *changes* in the outdoor temperature and learn its own strength. That way a wrong level or a missing sensor does no harm.
- The outdoor temperature is more useful for controlling the supply temperature in the boiler or heat pump.

### About the results

The simulated rooms are simplified, so a real room will give other numbers.

`tests/test_simulation.py` runs the complete integration in the same kind of room, with and without comfort cycles.

The charts in the README are drawn from the same kind of simulation. After changing the control, redraw them from the project folder with `python -m docs.generate_charts`.
