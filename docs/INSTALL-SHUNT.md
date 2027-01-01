# Installing the mixing valve control

> [!NOTE]
> **Beta.** The mixing valve control has only been tested in simulations. The tests on a real Shelly and a real mixing valve are not finished, including the failsafe script. Settings and behaviour may still change. Supervise it, and do not use it without a separate overheating protection. The room thermostats do not depend on it.

This guide connects an ESBE ARA600 3-point motor to a Shelly 2PM, with temperature sensors on the Shelly Plus Add-on.

> [!CAUTION]
> The Shelly 2PM and the motor use 230 V. In Sweden, Finland and many other countries, only a registered electrician may do this work. Disconnect all poles and check that there is no voltage before anyone opens the enclosure.

> [!IMPORTANT]
> This guide was written from public product information. The wiring sheets of the motor and the Shelly could not be checked. **If this guide and the sheets that came with your devices differ, the sheets are right.**

## What you need

| Part | Check |
| --- | --- |
| ESBE ARA600, 3-point | The label must say **230 V AC** and **3-point**. A Shelly 2PM switches its own supply voltage, so a 24 V motor must not be connected to it. Note the running time. |
| Shelly 2PM (Plus, Gen3 or Gen4) | See that Shelly lists your model as compatible with the add-on. Older models without "Plus" or a generation number are not. |
| Shelly Plus Add-on | For the supply sensor. It has room for up to 5 DS18B20. |
| One DS18B20 sensor | For the supply pipe. |
| Outdoor temperature sensor | Any temperature sensor in Home Assistant. An indoor sensor is optional. |
| Limit thermostat | A separate thermostat on the supply pipe that stops the pump by itself. **Required.** |
| Enclosure, circuit breaker and all-pole switch | Chosen by the electrician. |

## 1. Place the sensors and the protection

![The supply sensor and the limit thermostat are on the pipe after the mixing valve and the pump](images/shunt-placement.svg)

- **Supply sensor:** on the pipe *after* the mixing valve, if possible after the pump, where the water is well mixed. Clamp it tightly to bare metal with thermal paste and cover it with pipe insulation. On a plastic pipe it reacts slowly and shows too little; use a metal part or a sensor pocket.
- **Limit thermostat:** on the same pipe. Set it a few degrees above the highest water temperature, but not above what the floor tolerates. Wire it in series with the pump, so that it works when Home Assistant and the Shelly do not.
- **Outdoor sensor:** in the shade, normally on a north wall, away from ventilation outlets and windows.
- **Indoor sensor:** in a room without a thermostat, away from sun and heat sources.

## 2. Connect the cables

![Wiring of the Shelly 2PM, the ESBE motor, the add-on and the sensors](images/shunt-wiring.svg)

### 230 V side

| From | To |
| --- | --- |
| L, after the breaker and the switch | Shelly **L** |
| N | Shelly **N**, and the common (neutral) wire of the motor |
| Shelly **O1** | The motor wire that gives **warmer** water |
| Shelly **O2** | The motor wire that gives **colder** water |

- The wiring sheet of the motor shows which wire is the common one and which wire turns which way. Which direction gives warmer water also depends on how the valve is mounted. It does not matter if you choose wrong at first: step 5 tests it.
- Never connect O1 and O2 together, and never let them supply the same motor wire.
- Both outputs are in use, so a circulation pump needs its own relay. The pump must be suitable for the relay, or be switched through a contactor.
- Leave S1 and S2 unconnected, unless you want a manual switch.

### Sensor side

Plug the add-on into the back of the Shelly while the power is off. Connect the supply sensor:

| Sensor wire | Add-on |
| --- | --- |
| Supply, often red | **VCC** |
| Data, often yellow or white | **DATA** |
| Ground, often black | **GND** |

- The colours vary between manufacturers. Check the sheet of the sensor: a sensor with supply and ground swapped gets hot and can be destroyed.
- Keep the sensor cables apart from the 230 V cables, also inside the enclosure.
- More DS18B20 sensors can share the same three terminals, for example for outdoors. Long or star-shaped cables can make them unreliable.

## 3. Set up the Shelly

1. Connect the Shelly to your network and update its firmware.
2. Choose the profile. **Cover** is recommended.

   | Cover profile | Switch profile |
   | --- | --- |
   | Set the longest opening and closing time a little above the running time of the motor, for example 130 s for 120 s. | Set auto-off to **40 seconds** on both outputs. |
   | Turn off obstruction detection. | Set both outputs to be off after a power cut. |
   | The motor only uses about 5 VA. If the Shelly stops the movement after a moment, lower the idle power threshold of the motor. | |

   Calibration of the cover is not needed. This integration keeps track of the position.
3. Turn on the add-on in the settings of the Shelly, search for the DS18B20 sensor and add it. Restart the Shelly if it asks for it.
4. Warm the sensor in your hand to see that the temperature changes, and give it a name.
5. Set the reporting threshold of the temperature to the lowest value, 0.5 °C.

## 4. Add the Shelly to Home Assistant

1. Go to **Settings → Devices & services** and add the Shelly integration, or reload it if the Shelly was already there. The supply temperature appears as a sensor.
2. Compare the supply sensor with a thermometer on the pipe. A large difference normally means poor contact or missing insulation.

## 5. Test before you let Home Assistant control

Do this with the pump running and the heat source warm. Do not skip it: if the outputs are swapped, the protection in the software opens the valve instead of closing it.

- [ ] Turn on the output for **opening** for 10 seconds, or use *Open* and then *Stop* in the cover profile. The water gets **warmer** within a minute or two. If it gets colder, swap O1 and O2, or reverse the direction in the cover settings.
- [ ] Do the same with **closing**. The water gets colder.
- [ ] Measure the time from fully closed to fully open. Use it as the running time.
- [ ] Switch profile: turn on one output and leave it. It turns off after 40 seconds.
- [ ] Close the valve completely. The supply temperature falls close to the return temperature. If not, the valve leaks or the motor is mounted in the wrong position.
- [ ] Lower the limit thermostat until it trips. The pump stops. Set it back.

## 6. Add the mixing valve

Go to **Settings → Devices & services → Add integration → Smart Floor Heating Thermostat** and choose **Mixing valve (shunt), beta**.

| Setting | Choose |
| --- | --- |
| Supply temperature sensor | The DS18B20 on the supply pipe. *Not* the internal temperature of the Shelly. |
| Outdoor temperature sensor | Your outdoor sensor, from any integration |
| Motor as cover | The cover of the Shelly, if you use the cover profile |
| Relay for opening, Relay for closing | The two switches, if you use the switch profile |
| Running time | What you measured |
| Failsafe script on the Shelly | On is recommended, when everything else works. See [Failsafe script](SHELLY-SCRIPT.md). |
| Highest water temperature | What your floor tolerates, often 35 to 45 °C. Start low. |

The [README](../README.md#settings-of-the-mixing-valve) describes all settings. The valve first closes completely to find its position. After that, **Mixing valve status** shows *Regulating*, and the water approaches **Target water temperature** within about 15 minutes.

Watch the water temperature during the first day. Then adjust the curve, a little at a time.

## Troubleshooting

| Problem | Likely reason |
| --- | --- |
| The motor does not move, or only for a moment | The idle power threshold in the cover profile is too high, or the common wire is not connected. |
| The water gets hotter until the valve is closed by the protection | O1 and O2 are swapped. Repeat step 5. |
| The temperature swings | Poor contact between sensor and pipe, or a sensor far from the valve. Improve that first, then increase the pause between adjustments. |
| The status is *Sensor fault* | The add-on or the cable. Check that the sensor is visible in the Shelly. |
| A sensor sometimes shows 85 °C | The start value of a DS18B20 after a power failure. Check the supply and the cable. The valve closes meanwhile. |
| The status is *Waiting for flow* although the pump runs | Turn on *Also supplies rooms without a thermostat*, if there are such rooms. |
| The position does not match the valve | A difference is normal after some time and does not matter. If someone has turned the valve by hand, press **Calibrate mixing valve**. |

## Coarse temperature reports

The Shelly reports a new temperature when it has changed by at least 0.5 °C. The regulation was simulated with such reports, with running times of 60, 120 and 240 seconds and hot water of 45, 55 and 70 °C. The water stayed within about 0.6 °C of the target. An accepted deviation below 0.5 °C therefore has no effect with this sensor.

## Sources

- [ESBE: ARA600, 3-point](https://esbe.eu/group/products/rotary-valves/ara600-3-point)
- [Shelly Plus Add-on](https://shelly.com/blogs/documentation/shelly-plus-add-on)
- [Shelly 2PM Gen3](https://www.shelly.com/blogs/documentation/shelly-2pm-gen3)
- [Shelly API: Cover](https://shelly-api-docs.shelly.cloud/gen2/ComponentsAndServices/Cover)
- [Shelly API: Temperature](https://shelly-api-docs.shelly.cloud/gen2/ComponentsAndServices/Temperature)
