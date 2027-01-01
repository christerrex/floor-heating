// Failsafe for a mixing valve (shunt) on a Shelly 2PM with a Shelly Plus Add-on.
//
// Home Assistant normally controls the motor, and regularly tells this script the
// wanted water temperature. If Home Assistant goes silent, the script keeps the water
// at that temperature with the sensor on the add-on. It also closes the valve when the
// water is much too hot, whether Home Assistant is running or not.
//
// See docs/SHELLY-SCRIPT.md for installation and tests. This script does NOT replace
// a separate limit thermostat: it uses the same Shelly, sensor and motor.

var CONFIG = {
  profile: "cover",      // "cover", or "switch" for two separate outputs
  openOutput: 0,         // Switch profile: the output that gives warmer water
  closeOutput: 1,        // Switch profile: the output that gives colder water
  waterSensor: 100,      // Number of the supply sensor on the add-on
  runningTime: 120,      // Seconds from closed to fully open, as in Home Assistant
  minWater: 20,          // Lowest and highest water temperature, degrees C
  maxWater: 40,
  fallbackWater: 28,     // Used when Home Assistant has never given a temperature,
                         // and when it has been silent for longer than maxAge
  silence: 600,          // Seconds without Home Assistant before the script takes over
  maxAge: 86400,         // Seconds that the last temperature is used
  http: true             // Listen to signs of life over HTTP (manual installation)
};

var BUILD = "manual";    // Replaced when Home Assistant installs the script

var TICK = 10;           // Seconds between evaluations
var SETTLE = 90;         // Seconds for the water to settle after a pulse
var DEADBAND = 0.7;      // Accepted deviation, degrees C. The sensor reports steps of 0.5
var GAIN = 40;           // Assumed change for full travel, degrees C. High means careful
var MAX_PULSE = 20;      // Seconds
var HOT_MARGIN = 5;      // degrees C above maxWater: close, also if Home Assistant is alive
var SENSOR_GRACE = 120;  // Seconds without a temperature before the valve is closed
var NO_HEAT_PAUSE = 900; // Seconds to wait when opening does not help
var SAVE_INTERVAL = 3600;
var STORE = "shunt_failsafe";

var state = {
  mode: "starting",
  silent: 0,             // Seconds since Home Assistant was heard
  fallback: CONFIG.fallbackWater,
  target: null,          // Last temperature from Home Assistant
  heating: true,         // Whether Home Assistant wanted heating
  water: null,
  missing: 0,            // Seconds without a temperature
  busy: 0,               // Seconds left of the pulse
  wait: 0,               // Seconds until the next adjustment
  closing: 0,            // Seconds of closing without interruption
  opened: null,          // Temperature before the last opening
  expected: 0,           // Smallest rise that it should have caused
  useless: 0,            // Openings in a row that did not help
  cold: 0,               // Lowest temperature since then
  saved: null,
  sinceSave: SAVE_INTERVAL
};

function limit(value, low, high) {
  return Math.min(Math.max(value, low), high);
}

function readWater() {
  var status = Shelly.getComponentStatus("temperature", CONFIG.waterSensor);
  if (!status || typeof status.tC !== "number") return null;
  // 85 is also the start value of a DS18B20, but very hot water must be believed.
  if (status.tC < 0 || status.tC > 110) return null;
  return status.tC;
}

function report(result, code, message) {
  if (code) print("Shunt failsafe: command failed:", code, message);
}

// The Shelly itself ends the pulse, also if this script or Home Assistant stops.
function pulse(direction, seconds) {
  state.busy = seconds;
  if (CONFIG.profile === "cover") {
    Shelly.call(direction > 0 ? "Cover.Open" : "Cover.Close",
      { id: 0, duration: seconds }, report);
    return;
  }
  var start = direction > 0 ? CONFIG.openOutput : CONFIG.closeOutput;
  var other = direction > 0 ? CONFIG.closeOutput : CONFIG.openOutput;
  Shelly.call("Switch.Set", { id: other, on: false }, function (result, code, message) {
    if (code) {
      // Never start the motor when the other direction may still be on.
      report(result, code, message);
      return;
    }
    Shelly.call("Switch.Set", { id: start, on: true, toggle_after: seconds }, report);
  });
}

// Close completely, and a little more now and then. Limit switches stop the motor.
function close(mode) {
  state.mode = mode;
  state.opened = null;
  state.useless = 0;
  state.wait = SETTLE;
  if (state.busy > 0) return;
  if (state.closing > CONFIG.runningTime * 1.2) {
    state.closing += TICK;
    if (state.closing > CONFIG.runningTime * 1.2 + 600) state.closing = 0;
    return;
  }
  state.closing += MAX_PULSE;
  pulse(-1, MAX_PULSE);
}

function wantedWater() {
  var wanted = state.target;
  if (wanted === null || state.silent > CONFIG.maxAge) wanted = state.fallback;
  return limit(wanted, CONFIG.minWater, CONFIG.maxWater);
}

function regulate() {
  state.mode = "failsafe";
  state.closing = 0;
  if (state.busy > 0 || state.wait > 0) return;
  var error = wantedWater() - state.water;
  if (state.opened !== null) {
    // Do not open completely while there is no hot water, for example when a heat
    // pump makes tap water. Too hot water would come when the heat returns.
    state.useless = state.water - state.opened < state.expected ? state.useless + 1 : 0;
    state.cold = state.water;
    state.opened = null;
    if (state.useless >= 3 && error > 0) {
      state.wait = NO_HEAT_PAUSE;
      return;
    }
  }
  if (state.useless >= 5 && error > 0) {
    // Returning heat is noticed anyway, because the valve is already partly open.
    state.cold = Math.min(state.cold, state.water);
    if (state.water < state.cold + 1) return;
    state.useless = 0;
  }
  if (Math.abs(error) <= DEADBAND) return;
  var seconds = limit(Math.abs(error) / GAIN * CONFIG.runningTime / 2, 1, MAX_PULSE);
  seconds = Math.round(seconds * 10) / 10;
  if (error > 0) {
    state.opened = state.water;
    // A quarter of the assumed effect, but at least one step of the sensor.
    state.expected = Math.max(seconds / CONFIG.runningTime * GAIN / 4, 0.5);
  }
  state.wait = seconds + SETTLE;
  pulse(error > 0 ? 1 : -1, seconds);
}

// Remember the temperature over a power cut, but spare the flash memory.
function save() {
  state.sinceSave += TICK;
  if (state.target === null || state.sinceSave < SAVE_INTERVAL) return;
  var value = (state.heating ? "1" : "0") + "," + Math.round(state.target);
  if (value === state.saved) return;
  state.saved = value;
  state.sinceSave = 0;
  Shelly.call("KVS.Set", { key: STORE, value: value }, report);
}

function load() {
  Shelly.call("KVS.Get", { key: STORE }, function (result, code) {
    if (code || !result || typeof result.value !== "string") return;
    var parts = result.value.split(",");
    var target = Number(parts[1]);
    // Home Assistant may already have sent a newer temperature.
    if (isNaN(target) || state.target !== null) return;
    state.heating = parts[0] !== "0";
    state.target = target;
    state.saved = result.value;
  });
}

function tick() {
  state.silent += TICK;
  state.busy = Math.max(state.busy - TICK, 0);
  state.wait = Math.max(state.wait - TICK, 0);
  save();

  var water = readWater();
  state.missing = water === null ? state.missing + TICK : 0;
  if (water !== null) state.water = water;
  var alone = state.silent >= CONFIG.silence;

  if (water !== null && water > CONFIG.maxWater + HOT_MARGIN) {
    close("too_hot");
  } else if (!alone) {
    state.mode = "standby";
    state.closing = 0;
    state.opened = null;
    state.useless = 0;
  } else if (!state.heating) {
    close("heating_off");
  } else if (state.missing >= SENSOR_GRACE) {
    close("sensor_fault");
  } else if (water !== null) {
    regulate();
  }
}

function parseQuery(query) {
  var result = {};
  var parts = (query || "").split("&");
  for (var i = 0; i < parts.length; i++) {
    var pair = parts[i].split("=");
    if (pair.length === 2) result[pair[0]] = pair[1];
  }
  return result;
}

// Home Assistant calls this when it has installed the script. Returns the mode.
function beat(target, heating, fallback) {
  state.target = target;
  state.heating = heating;
  state.silent = 0;
  if (typeof fallback === "number") state.fallback = fallback;
  return state.mode;
}

// Manual installation: http://<address>/script/<id>/heartbeat?target=35.5&heating=1
function heartbeat(request, response) {
  var query = parseQuery(request.query);
  var target = query.target === undefined ? NaN : Number(query.target);
  var valid = !isNaN(target) && target >= 5 && target <= 70;
  if (valid) {
    beat(target, query.heating !== "0");
  }
  // Without a valid target, this only shows the state.
  response.code = query.target === undefined || valid ? 200 : 400;
  response.body = JSON.stringify({
    mode: state.mode,
    silent: state.silent,
    water: state.water,
    target: wantedWater(),
    heating: state.heating
  });
  response.send();
}

load();
if (CONFIG.http) HTTPServer.registerEndpoint("heartbeat", heartbeat);
Timer.set(TICK * 1000, true, tick);
print("Shunt failsafe started");
