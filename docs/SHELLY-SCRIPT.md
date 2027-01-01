# Failsafe script for the Shelly

> [!NOTE]
> **Beta.** The mixing valve control has only been tested in simulations. The tests on a real Shelly and a real mixing valve are not finished, including the failsafe script. Settings and behaviour may still change. Supervise it, and do not use it without a separate overheating protection. The room thermostats do not depend on it.

A script that runs inside the Shelly 2PM. Home Assistant installs it for you. It takes care of the mixing valve when Home Assistant is down. It only needs the supply temperature sensor on the Shelly Plus Add-on.

> [!WARNING]
> The script is **not** an overheating protection. It uses the same Shelly, sensor and motor as Home Assistant, so it does not help if one of them fails. The separate limit thermostat is still required.

## What it does

| Situation | The script |
| --- | --- |
| Home Assistant works | Only watches |
| No signal from Home Assistant for 10 minutes | Takes over, and keeps the water at the last temperature that Home Assistant wanted |
| No signal for 24 hours | Uses a fixed temperature, 28 °C. The weather may have changed, and the script does not know the outdoor temperature. |
| The Shelly restarts, for example after a power cut | Remembers the last temperature, rounded to whole degrees |
| The heating was turned off in Home Assistant, or not needed | Keeps the valve closed |
| The water is more than 5 °C above the highest temperature | Closes the valve, **also when Home Assistant works** |
| The supply sensor fails while Home Assistant is down | Closes the valve after 2 minutes |
| Opening does not help, because there is no hot water | Waits instead of opening completely |
| Home Assistant is back | Lets go at once |

Every motor pulse is at most 20 seconds and is ended by the Shelly itself, so a pulse cannot get stuck if the script or Home Assistant stops in the middle.

The room thermostats do not work without Home Assistant: their valves stay where they are. A circulation pump controlled by Home Assistant also stays as it is.

## Install it with Home Assistant

1. Add the Shelly to Home Assistant with the Shelly integration. The motor outputs and the supply sensor must be on the **same** Shelly.
2. Open the mixing valve under **Settings → Devices & services → Smart Floor Heating Thermostat → Configure**. In the last step, turn on **Failsafe script on the Shelly**.
3. Wait two minutes. The sensor **Failsafe on the Shelly** shows *Standby*.

Home Assistant then does the rest:

| When | What happens |
| --- | --- |
| The setting is turned on | The script is created, with the running time, limits, outputs and sensor from your settings. It starts by itself after a power cut. |
| Every minute | Home Assistant sends the wanted temperature. This is also the sign of life. |
| You change a setting, or update this integration | The script is replaced if it has changed. |
| The script has stopped | It is started again. |
| The setting is turned off, or the mixing valve is removed | The script is deleted. Otherwise it would take over after 10 minutes. |

Your other scripts on the Shelly are not touched. The connection and the password of the Shelly integration are used, so no address is needed and nothing is opened on the network.

After 24 hours without Home Assistant, the script uses the temperature that the curve gives at 0 °C outdoors, instead of 28 °C.

If it does not work for 15 minutes, a message appears under **Settings → Repairs**. The mixing valve still works.

> [!NOTE]
> Home Assistant has no official way for one integration to run a script on a Shelly. This integration therefore uses the connection inside the Shelly integration, which can change in a new version. If that happens, you get the message above and can install the script by hand.

## Test it

- [ ] **Failsafe on the Shelly** shows *Standby*.
- [ ] Stop Home Assistant and wait 15 minutes. The water stays at about the same temperature. On the web page of the Shelly, you can see that the outputs are used now and then.
- [ ] Start Home Assistant. The sensor shows *Standby* again within a few minutes.

The valve may close for a few minutes when Home Assistant starts, to find its position.

## Install it by hand

Only needed if the installation above does not work. Turn off **Failsafe script on the Shelly** first.

1. Open the web page of the Shelly and go to **Scripts**. Create a new script and paste the contents of [`shunt_failsafe.js`](../custom_components/smart_floor_heating/shelly/shunt_failsafe.js).
2. Change `CONFIG` at the top:

   | Setting | Meaning |
   | --- | --- |
   | `profile` | `"cover"` or `"switch"`, as the Shelly is set |
   | `openOutput`, `closeOutput` | Only for the switch profile: 0 is O1, and 1 is O2 |
   | `waterSensor` | Number of the supply sensor. The first sensor on the add-on is normally 100. |
   | `runningTime` | The running time of the motor in seconds, as in Home Assistant |
   | `minWater`, `maxWater` | Limits, as in Home Assistant |
   | `fallbackWater` | A temperature that protects the house but is always safe for the floor |

3. Save and start the script, and turn on **Run on startup**. Note its number, which is 1 for the first script.
4. Open `http://<address of the Shelly>/script/1/heartbeat` in a browser. It shows `"mode": "standby"` and the right water temperature.
5. Add this to `configuration.yaml`, and change the address, the script number and the names of the sensors. Give the Shelly a fixed address in your router.

```yaml
rest_command:
  shunt_heartbeat:
    url: "http://192.168.1.50/script/1/heartbeat?target={{ target }}&heating={{ heating }}"
    timeout: 10

automation:
  - id: shunt_heartbeat
    alias: "Shunt heartbeat"
    triggers:
      - trigger: time_pattern
        minutes: "/1"
      - trigger: homeassistant
        event: start
    conditions:
      - condition: template
        value_template: >
          {{ has_value('sensor.floor_mixing_valve_status')
             and has_value('sensor.floor_target_water_temperature') }}
    actions:
      - action: rest_command.shunt_heartbeat
        data:
          target: "{{ states('sensor.floor_target_water_temperature') }}"
          heating: "{{ 0 if is_state('sensor.floor_mixing_valve_status', ['off', 'no_heating_needed']) else 1 }}"
```

If you already have `automation:` in the file, add only the list item under it. Restart Home Assistant afterwards. If Home Assistant shows °F, the script gets the wrong temperature: it is made for °C.

With the manual installation, anyone on your network can open the address and change the temperature between `minWater` and `maxWater`. Remember to delete the script if you remove the mixing valve.

## Limits

- The script was tested in a JavaScript engine with a simulated Shelly and mixing valve, not on a real Shelly. Make the tests above.
- Do not make the Shelly reachable from the internet.
- The script needs a Shelly of generation 2 or later with room for one more script.
- The last temperature is saved at most once per hour, to spare the memory of the Shelly.
- In the switch profile, the auto-off of 40 seconds from the [installation guide](INSTALL-SHUNT.md#3-set-up-the-shelly) is still useful.

## Sources

- [Shelly API: Script](https://shelly-api-docs.shelly.cloud/gen2/ComponentsAndServices/Script)
- [Shelly scripts: HTTP server](https://shelly-api-docs.shelly.cloud/gen2/Scripts/APIs/HTTPServer)
- [Shelly scripts: language](https://shelly-api-docs.shelly.cloud/gen2/Scripts/ShellyScriptLanguageFeatures)
- [Shelly API: Cover](https://shelly-api-docs.shelly.cloud/gen2/ComponentsAndServices/Cover)
- [Shelly API: Switch](https://shelly-api-docs.shelly.cloud/gen2/ComponentsAndServices/Switch/)
