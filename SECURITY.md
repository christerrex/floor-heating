# Safety and security

Assessment of version 0.6.0, made in December 2026 with Home Assistant 2026.10.4 and 2026.1.2. It is based on a code review, static analysis, automated tests and simulations. It has not been tested on real actuators and floors, and it is not a certification.

**Summary:** no known vulnerabilities, no third-party modules in use and a negligible load on Home Assistant. The remaining risks are physical: software cannot replace the overheating protection of the heating system.

## Requirements for safe use

1. The heating system must limit the water temperature by itself, with a mixing valve and an overheating protection that work without Home Assistant.
2. Without power, the actuators should go to the position that is safe in your house. That is normally closed.
3. Use the failsafe mode *Valve open* only if the floor tolerates continuous heating at the limited water temperature.
4. Set a duration when you open the valve by hand.

## Physical safety

| Event | What happens |
| --- | --- |
| Sensor unavailable, or not a number | The last temperature is used for 10 minutes, then the failsafe mode applies. |
| Sensor reports an error code, such as -127 or 85 °C | Readings outside -40 to 60 °C count as unavailable. |
| Sensor frozen at a low value | If the valve has been open for 6 hours (adjustable) without a report from the sensor, the sensor counts as unavailable until it reports again. A sensor that only reports changes can trigger this in a room that does not get warmer. |
| The room does not get warmer although it is heated | A repair issue is shown after 48 hours (adjustable). The heating continues. |
| Actuator does not follow | It is commanded again, first after 30 seconds and then at growing intervals up to about 10 minutes. The log warns once. |
| Clock set back, for example after a power cut | Stored times are moved along, so the valve is not locked in its position. |
| Power cut, or Home Assistant crashes | At most the last 30 minutes of learning are lost. The settings are kept. |
| Stored data damaged | The thermostat starts with the initial settings and the log warns. |
| Thermostat removed | Its valves are closed. |

### Remaining risks

| Risk | Consequence | What you can do |
| --- | --- | --- |
| Home Assistant stops or crashes while the valve is open | The valve stays open until Home Assistant is back | Requirement 1. Some actuators and relays also have an automatic switch-off timer; set it to well above the normal opening time. |
| The frozen sensor timeout is turned off | A frozen sensor can cause heating without a limit | Turn it off only for a reliable sensor, or add your own alert. |
| Relay or valve stuck open | The floor is heated without control | Requirement 1 |
| Sensor shows a plausible but wrong value, or keeps reporting an old one | The room gets too warm or too cold | Place the sensor well and replace its battery in time. |
| Sensor frozen at a high value | The room is not heated | Add an alert for a sensor that has not changed for long. |
| Manual opening without a duration, or the failsafe mode *Valve open* | Heating without a limit | Requirements 3 and 4 |
| The floor itself gets too warm | Damage to a sensitive floor covering | The floor temperature is not measured. Requirement 1. |

## Information security

| Area | Assessment |
| --- | --- |
| Network | The integration makes no connections and opens no ports. |
| Personal data | Nothing is sent anywhere. Settings, state and the learned model are stored in the Home Assistant configuration folder. |
| Credentials | None are used or stored. |
| Code execution | No dynamic code, shell commands or templates. |
| Files | Only through the storage helper of Home Assistant. |
| Permissions | The actions are entity actions, so the user permissions of Home Assistant apply. Anyone who may control the climate entity may also open the valve without a time limit. |
| Actuators | Only the configured entities are commanded, and only to open and close. |

Like all custom integrations, this one runs inside Home Assistant with full access to it. Install it only from a source you trust, and read the changes before updating.

## Modules in use

### In Home Assistant

`requirements` in `manifest.json` is empty: nothing is downloaded when the integration is installed.

| Module | Used for | Assessment |
| --- | --- | --- |
| Python standard library | Mathematics, time, data structures, logging | Follows the Python version of Home Assistant. |
| Home Assistant | Entities, settings, timers, storage | Only helpers that Home Assistant offers to integrations. |
| `probatio`, or `voluptuous` in older versions | Checking settings and action data | Included in Home Assistant, which decides the version. No known vulnerabilities. |

### Only for development

These are listed in `requirements_test.txt` and are never installed in Home Assistant by the integration.

| Module | License | Assessment |
| --- | --- | --- |
| `pytest-homeassistant-custom-component` 0.13.375 | MIT | No known vulnerabilities |
| `habluetooth` 7.1.2 | Apache 2.0 | No known vulnerabilities. Deliberately old: it must match the tested Home Assistant version. |

The check covered these packages, not everything that they install in turn. Install them in a virtual environment.

## Load on Home Assistant

Measured in a simulated zone with a temperature report every minute:

| Resource | Per zone |
| --- | --- |
| CPU | Less than 2 seconds per day on the development computer, including the simulation. Expect more on a Raspberry Pi, but still a negligible part of the day. |
| Memory | About 0.1 MB, and the learned model does not grow |
| Database | About 2,200 state changes per day |
| Storage | About 100 writes of 3 kB per day. When the valve does not move, one write every 30 minutes. |

A sensor that reports many times per second is limited to one calculation per 10 seconds after a short burst, plus the regular one every 30 seconds. All calculations are short and nothing waits for a reply, so Home Assistant is not blocked. If the database grows too much, [exclude](https://www.home-assistant.io/integrations/recorder/) the sensors you do not need.

## How it was tested

- `tests/test_robustness.py` provokes the events above. It also runs 1,600 random events, such as failures, commands and restarts, and checks that the safety rules hold and that no error is logged.
- 25 reloads in a row leave no timers or listeners behind.
- Bandit (security analysis) and hassfest (the validator of Home Assistant) report no problems.
- All tests pass on both Home Assistant versions, except the icon test, which is skipped on 2026.1.2.

## Looking ahead

| Expected change | Risk | Preparation |
| --- | --- | --- |
| Home Assistant changes or removes functions | Medium. The most likely reason for the integration to stop working. The thermostat is then not loaded and **the valves stay where they are**. | Run the tests with the new version before updating Home Assistant. Read the release notes for custom integrations. |
| `voluptuous` disappears completely | Low | Already handled: `compat.py` uses `probatio` when it exists. When support for older versions is dropped, the file can be removed. |
| A new Python version | Low | Only common parts of the standard library are used. |
| A vulnerability in Home Assistant or its modules | Low for this integration, which receives no data from the network | Keep Home Assistant updated. |
| The test modules become outdated | Low, affects only development | Update both lines in `requirements_test.txt` together. |
| A manipulated release, or a hijacked GitHub account | Low probability, serious consequence | Two-factor authentication, protected main branch, and review of all contributions. |
| The integration is no longer maintained | Grows with time | The license allows others to continue. A thermostat that no longer loads must be replaced: check that the heating is controlled after every major update. |

### For every release

1. Run `scripts/check.sh`: the tests with the oldest supported and the latest Home Assistant version, bandit and hassfest.
2. Run `uvx pip-audit -r requirements_test.txt --no-deps --disable-pip`.
3. Keep `requirements` empty if possible. Every new module needs a reason and an entry in this document.
4. Update this assessment, at least once a year.

These steps do not run by themselves yet. A GitHub Actions workflow that also runs every week would detect incompatible Home Assistant versions early.

## Reporting a problem

Do not describe vulnerabilities in a public issue. Use *Report a vulnerability* on the **Security** tab of the GitHub repository. It must be enabled in the repository settings when the project is published.
