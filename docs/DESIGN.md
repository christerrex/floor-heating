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
| `config_flow.py` | Setup and options. |

The controller is evaluated when the temperature changes, on user commands, when a timed event is due and every 30 seconds. A sensor may cause five evaluations in a row and then one per 10 seconds.

## Control rules

The first matching rule decides the valve position:

1. A manual command is active: as commanded.
2. The thermostat is off: closed.
3. The temperature has been unavailable for 10 minutes: the failsafe mode, closed (default) or open.
4. No temperature has been received yet: unchanged.
5. There is heat demand: open.
6. A comfort cycle is active: open.
7. Otherwise: closed.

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
response = max(tau / 2, 0.5 h)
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

## Storage

The state and the learned model of each zone are saved 10 seconds after a valve movement or a user command, after 30 minutes without either, and when Home Assistant stops. After a restart, the model calculates how the floor has cooled down or heated up meanwhile, with the stored valve position. The time without measurements does not count as learning.

## Learning

Ten time constants from 0.25 to 9 h are followed in parallel. Every half hour, the temperature change during the last hour is compared with the average floor heat for each of them, with linear regression. The slope is `gain`. Old windows slowly lose weight. The time constant with the smallest error is used, if it is clearly better than the current one.

Windows with a change of more than 3 °C, or with a floor heat close to the average, are not used. The latter keeps the model from drifting while the temperature is steady.

### Heat from something else

Heat from a stove or the sun would be credited to the floor, and give a wrong `gain` and `tau`. Learning therefore pauses while the room is more than 0.5 °C above the target, and for 3 hours afterwards, because the heat lingers. The balance is still corrected.

After the target has been lowered, the room is also too warm, but because of the floor. That cooling is valuable to learn from. The old target therefore applies in the comparison until the room has cooled down to the new one.

## Simulation results

`tests/test_predictor.py` simulates four rooms with different floors, weather that swings 3 °C up and down each day, and a sensor with a resolution of 0.1 °C. The table compares the initial hysteresis of 0.3 °C with predictive control.

| Floor | Outdoor | RMS deviation, steady target | Overshoot, target +1 °C | Overshoot, target +2 °C |
| --- | --- | --- | --- | --- |
| standard | 0 °C | 0.44 → 0.04 °C | 0.70 → 0.06 °C | 0.87 → 0.07 °C |
| standard | 8 °C | 0.56 → 0.05 °C | 1.02 → 0.08 °C | 1.13 → 0.07 °C |
| standard | 0 °C, sunny days, noisy sensor | 0.39 → 0.05 °C | 0.70 → 0.17 °C | 0.92 → 0.17 °C |
| heavy | 0 °C | 0.43 → 0.05 °C | 0.91 → 0.08 °C | 0.98 → 0.08 °C |
| heavy | 8 °C | 0.51 → 0.05 °C | 1.17 → 0.09 °C | 1.14 → 0.09 °C |
| heavy | 0 °C, sunny days, noisy sensor | 0.39 → 0.09 °C | 1.01 → 0.25 °C | 0.91 → 0.22 °C |
| light | 0 °C | 0.38 → 0.04 °C | 0.62 → 0.08 °C | 0.68 → 0.06 °C |
| light | 8 °C | 0.49 → 0.04 °C | 0.93 → 0.10 °C | 0.97 → 0.10 °C |
| light | 0 °C, sunny days, noisy sensor | 0.36 → 0.04 °C | 0.62 → 0.12 °C | 0.64 → 0.12 °C |
| leaky | 0 °C | 0.39 → 0.04 °C | 0.66 → 0.07 °C | 0.80 → 0.07 °C |
| leaky | 8 °C | 0.55 → 0.05 °C | 0.95 → 0.09 °C | 1.21 → 0.07 °C |
| leaky | 0 °C, sunny days, noisy sensor | 0.37 → 0.04 °C | 0.75 → 0.12 °C | 0.78 → 0.12 °C |
| **Average** | | **0.44 → 0.05 °C** | **0.84 → 0.11 °C** | **0.92 → 0.10 °C** |

With a minimum cycle time of 10 instead of 3 minutes, the averages are 0.07, 0.14, 0.13 °C.

### Other heat

A stove burns for 5 hours every evening for 8 days. Three days after the last fire, the target is raised by 1 °C. The table shows the average of the four floors, and the worst in brackets.

| Stove | Learning protection | RMS deviation after the last fire | Time to 0.2 °C below the raised target |
| --- | --- | --- | --- |
| 1 °C per hour | No | 0.06 (0.11) °C | 2.4 (6.7) h |
| 1 °C per hour | Yes | 0.04 (0.05) °C | 2.1 (3.7) h |
| 2.5 °C per hour | No | 0.15 (0.23) °C | 10.3 (over 24) h |
| 2.5 °C per hour | Yes | 0.04 (0.05) °C | 1.5 (3.0) h |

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
