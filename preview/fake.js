// A pretend Home Assistant, in an invented home, for looking at the house pages. Nothing here talks to a real one.
// The readings are realistic but the places on the map are made up.
import { copy } from "../custom_components/house_lookout/frontend/edit.js";

export const ZONE = "Europe/London";
const HOUR = 3_600_000;
const PRICES = [27.4, 25.4, 12.5, 9.5, 8.1, 2.8, 7, 1.3, 1.1, -0.1, -2.5, -1.7, -4.4, -3.9, -2.1, -2.8, -3.1, -3.3, -4.2, -3.7, -4, -3.2, -2.9, -3.2, -3.3, -2.3, -1.3, 1.7, 0.9, 3.8, 2.3, 2.9, 0.7, 2.2, 2.4, 4.1, 2.3, 4.4, 5.8, 8.1, 10.5, 13.4, 14.9, 19.2, 31.4, 32.6, 32.4, 31.8];
const WATER = [0.31, 0.28, 0.35, 0.42, 0.38, 0.24, 0.12];
const iso = (time) => new Date(time).toISOString();

export function makeStates(now) {
  const states = {};
  const add = (id, state, attributes = {}, changed = now - 3 * HOUR) => { states[id] = { entity_id: id, state: String(state), attributes, last_changed: iso(changed), last_updated: iso(now - 60_000), last_reported: iso(now - 60_000) }; };
  const degrees = (id, value, name) => add(id, value, { unit_of_measurement: "°C", device_class: "temperature", friendly_name: name });
  const humid = (id, value) => add(id, value, { unit_of_measurement: "%", device_class: "humidity" });
  const power = (id, value) => add(id, value, { unit_of_measurement: "W", device_class: "power", friendly_name: `${id.split(".")[1].replaceAll("_", " ")}` });
  const light = (id, on, name, extra = {}) => add(id, on ? "on" : "off", { supported_color_modes: ["brightness"], brightness: on ? 180 : null, friendly_name: name, ...extra }, now - 2 * HOUR - 360_000);
  add("weather.home", "cloudy", { temperature: 11.7, wind_speed: 34.9, wind_speed_unit: "km/h", friendly_name: "Home" });
  add("sun.sun", "below_horizon");
  add("input_select.home_mode", "Evening", { friendly_name: "Home Mode" });
  add("sensor.rate", 27.4, { unit_of_measurement: "p/kWh", friendly_name: "Electricity rate" });
  add("sensor.demand", 206, { unit_of_measurement: "W", friendly_name: "Electricity demand" });
  add("sensor.heating_status", "away", { friendly_name: "Heating status" });
  add("climate.hall", "heat", { hvac_modes: ["off", "heat"], min_temp: 5, max_temp: 30, current_temperature: 14.3, current_humidity: 58, temperature: 13.5, friendly_name: "Hall" });
  add("sensor.parcel", "Parcel in Box", { friendly_name: "Parcel box" });
  add("input_boolean.parcel", "on", { friendly_name: "Parcel in box" });
  add("sensor.bin", "No upcoming collection dates", { friendly_name: "Next bin" });
  add("sensor.bin_days", "No upcoming collection dates", { friendly_name: "Next bin days" });
  add("binary_sensor.bin_soon", "off", { friendly_name: "Bin soon" });
  const slot = Math.floor(now / (HOUR / 2)) * (HOUR / 2);
  const rates = PRICES.map((price, i) => ({ start: iso(slot + i * (HOUR / 2)), end: iso(slot + (i + 1) * (HOUR / 2)), value_inc_vat: price / 100 }));
  add("event.today", iso(now), { rates: rates.slice(0, 12), friendly_name: "Today’s prices" });
  add("event.tomorrow", iso(now), { rates: rates.slice(12), friendly_name: "Tomorrow’s prices" });
  add("sensor.forecast", 13.65, { friendly_name: "Indoor forecast", forecast: Array.from({ length: 289 }, (_, i) => ({ datetime: iso(now + i * 300_000), temperature: Math.max(13.65, 14.3 - i * 0.0039), outdoor_temperature: Number((11 - 1.7 * Math.sin(i / 60) - i / 200).toFixed(2)), target_temperature: 13.5, heating_demand_percent: (i >= 130 && i < 148) || i >= 245 ? 30 : 0 })) });
  add("sensor.electricity_cost", 0.77, { unit_of_measurement: "GBP", friendly_name: "Electricity cost" });
  add("sensor.gas_cost", 0.29, { unit_of_measurement: "GBP", friendly_name: "Gas cost" });
  add("sensor.electricity_used", 1.9, { unit_of_measurement: "kWh", device_class: "energy", friendly_name: "Electricity used today" });
  add("sensor.gas_used", 3200, { unit_of_measurement: "Wh", device_class: "energy", friendly_name: "Gas used today" });
  add("sensor.car_charger_power", 0, { unit_of_measurement: "kW", device_class: "power", friendly_name: "Car charger power" }); power("sensor.cabin_heater_power", 0); power("sensor.desk_power", 84);
  add("sensor.meter", 84.36, { unit_of_measurement: "m³", friendly_name: "Water meter" });
  add("sensor.flow", 0, { unit_of_measurement: "m³/h", friendly_name: "Water flow" });
  add("binary_sensor.meter_problem", "off", { friendly_name: "Water meter problem" });
  add("sensor.meter_time", iso(now - 90_000), { friendly_name: "Water meter time" });
  add("camera.meter", "idle", { friendly_name: "Water meter camera", entity_picture: "/preview/meter.svg" });
  degrees("sensor.living_temperature", 14.5, "Living Room Sensor"); humid("sensor.living_humidity", 58.5);
  degrees("sensor.hall_temperature", 14.3, "Hallway"); degrees("sensor.bedroom_temperature", 14.9, "Bedroom"); humid("sensor.bedroom_humidity", 58);
  degrees("sensor.study_temperature", 14.19, "Study"); humid("sensor.study_humidity", 65.3); degrees("sensor.laundry_temperature", 17.1, "Laundry"); humid("sensor.laundry_humidity", 53.5);
  degrees("sensor.sun_room_temperature", 10.9, "Sun Room"); humid("sensor.sun_room_humidity", 74); degrees("sensor.workshop_temperature", 11.25, "Workshop"); humid("sensor.workshop_humidity", 68.4);
  degrees("sensor.garden_temperature", 12.1, "Garden"); add("sensor.garden_light", 1, { unit_of_measurement: "lx", friendly_name: "Garden light level" });
  light("light.corner", true, "Corner Lamp Light"); light("light.bookshelf", false, "Bookshelf Lights"); light("light.picture", false, "Picture Light"); light("light.reading_lamp", false, "Reading Lamp");
  const fan = (id, name) => add(id, "off", { supported_features: 61, percentage: 16, percentage_step: 100 / 6, friendly_name: name });
  fan("fan.living", "Living Room Ceiling Fan"); fan("fan.bedroom", "Bedroom Ceiling Fan");
  add("switch.table", "off", { friendly_name: "Side Table" }); power("sensor.table_power", 0); add("switch.charger", "off", { friendly_name: "Charger" }); power("sensor.charger_power", 0);
  add("switch.kitchen", "on", { friendly_name: "Kitchen Lights" }, now - 2 * HOUR - 360_000); power("sensor.kitchen_power", 23); add("switch.worktop", "unavailable", { friendly_name: "Worktop Light" });
  add("input_boolean.early_heating", "off", { friendly_name: "Early Heating" });
  for (const [id, value, name] of [["number.low", 16, "Low temperature"], ["number.high", 19.5, "High temperature"]]) add(id, value, { min: 5, max: 30, step: 0.5, unit_of_measurement: "°C", friendly_name: name });
  light("light.stairs", false, "Stair Lights"); add("switch.tablet", "off", { friendly_name: "Tablet Charger" }); add("sensor.tablet_battery", 11, { unit_of_measurement: "%", device_class: "battery", friendly_name: "Tablet battery" });
  light("light.left_lamp", true, "Left Lamp"); light("light.right_lamp", true, "Right Lamp");
  add("switch.dryer", "unavailable", { friendly_name: "Dryer" }); add("input_boolean.dryer", "off", { friendly_name: "Dryer timer" });
  light("light.workshop_bars", false, "Workshop Light Bars"); states["light.workshop_bars"].state = "unavailable";
  add("switch.floor_lamp", "off", { friendly_name: "Floor Lamp" }); add("switch.bench", "off", { friendly_name: "Bench" }); power("sensor.bench_power", 0); add("switch.saw", "off", { friendly_name: "Saw" }); power("sensor.saw_power", 0);
  add("climate.workshop_heater", "off", { hvac_modes: ["fan_only", "heat", "off"], min_temp: 5, max_temp: 35, temperature: 18.5, current_temperature: 11, friendly_name: "Workshop Heater" });
  light("light.garden", false, "Garden Light"); add("input_boolean.sprinkler", "off", { friendly_name: "Sprinkler" });
  add("switch.fish_tank", "off", { friendly_name: "Fish Tank" });
  add("sensor.estate_battery", 62, { unit_of_measurement: "%", device_class: "battery", friendly_name: "Estate battery" }); add("sensor.estate_range", 171.4, { unit_of_measurement: "mi", friendly_name: "Estate range" });
  add("sensor.hatchback_battery", 82, { unit_of_measurement: "%", device_class: "battery", friendly_name: "Hatchback battery" }); add("sensor.hatchback_range", 118.6, { unit_of_measurement: "mi", friendly_name: "Hatchback range" });
  const zone = (id, name, latitude, longitude) => add(id, 0, { friendly_name: name, latitude, longitude, radius: 100, icon: "mdi:home" });
  zone("zone.harbour_house", "Harbour House", 51.4779, -0.0015); zone("zone.allotment", "Allotment", 51.5007, -0.1246); zone("zone.mill_cottage", "Mill Cottage", 51.5138, -0.0984);
  return states;
}

const DAY = 24 * HOUR;
/** [id, name, zone, how long ago they arrived, battery, charging, has a picture] */
export const FAMILY = [
  ["sam", "Sam", "zone.harbour_house", 2.7 * HOUR, 45, false, true], ["alex", "Alex", "zone.harbour_house", 2.7 * HOUR, 55, false, true],
  ["robin", "Robin", "zone.allotment", 7.1 * HOUR, 80, false, true], ["morgan", "Morgan", "zone.allotment", 7.2 * HOUR, 90, false, true],
  ["casey", "Casey", "zone.mill_cottage", 1 * DAY, 45, false, true], ["jules", "Jules", "zone.mill_cottage", 1 * DAY, 30, false, false],
  ["frankie", "Frankie", "zone.harbour_house", 4 * DAY, 100, true, true], ["billie", "Billie", "zone.harbour_house", 3 * DAY, 70, true, false],
];

export function addPeople(states, family, now) {
  return family.map(([key, name, zone, ago, battery, charging, picture, extra = {}]) => {
    const place = states[zone]?.attributes ?? {};
    const id = `device_tracker.life360_${key}`;
    states[id] = { entity_id: id, state: extra.driving ? "driving" : place.friendly_name ?? zone, last_changed: iso(now - ago), last_updated: iso(now), attributes: {
      friendly_name: `Life360 ${name}`, in_zones: states[zone] ? [zone] : [], latitude: place.latitude ?? 51.48, longitude: place.longitude ?? -0.05, gps_accuracy: 15,
      last_seen: iso(now - (extra.seen ?? 60_000)), at_loc_since: iso(now - ago), battery_level: battery, battery_charging: charging, driving: Boolean(extra.driving), speed: extra.speed ?? 0,
      attribution: "Data provided by life360.com", ...(extra.picture || picture ? { entity_picture: extra.picture ?? `/preview/faces.svg#${key}` } : {}) } };
    return { id: key, name, ref: { id: null, entity_id: id }, tracker: null };
  });
}

const ref = (id) => (id ? { id: null, entity_id: id } : null);
const control = (name, id, options = {}) => ({ id: name.toLowerCase().replace(/[^a-z]+/g, "_"), name, ref: ref(id), style: options.style ?? { fan: "slider", climate: "target", number: "target" }[id.split(".")[0]] ?? "toggle", light: options.light ?? id.startsWith("light."), details: (options.details ?? []).map(([entity, label = ""]) => ({ ref: ref(entity), label })) });
const room = (name, area, temperature, humidity, controls, light_level = null) => ({ id: name.toLowerCase().replace(/[^a-z]+/g, "_"), name, area_id: area, temperature: ref(temperature), humidity: ref(humidity), light_level: ref(light_level), controls, known: [] });

export const makeLayout = (people) => ({
  theme: "home_assistant", sections: ["status", "household", "rooms", "forecast", "energy", "water", "cars"].map((key) => ({ key, visible: true })),
  slots: Object.fromEntries(Object.entries({
    weather: "weather.home", mode: "input_select.home_mode", rate: "sensor.rate", demand: "sensor.demand", climate: "climate.hall", heating_status: "sensor.heating_status", parcel: "sensor.parcel", parcel_alert: "input_boolean.parcel", parcel_tap: "input_boolean.parcel",
    bin: "sensor.bin", bin_when: "sensor.bin_days", bin_alert: "binary_sensor.bin_soon", forecast: "sensor.forecast", rates_today: "event.today", rates_tomorrow: "event.tomorrow", cost_electricity: "sensor.electricity_cost", cost_gas: "sensor.gas_cost", use_electricity: "sensor.electricity_used", use_gas: "sensor.gas_used",
    water_meter: "sensor.meter", water_flow: "sensor.flow", water_problem: "binary_sensor.meter_problem", water_time: "sensor.meter_time", water_camera: "camera.meter",
  }).map(([key, id]) => [key, ref(id)])),
  household: "tiles", limits: { high: 800, very_high: 1200 },
  places: [{ id: "harbour", ref: ref("zone.harbour_house"), name: "Harbour" }, { id: "mill", ref: ref("zone.mill_cottage"), name: "The mill" }],
  people, cars: [{ id: "estate", name: "Estate", battery: ref("sensor.estate_battery"), range: ref("sensor.estate_range") }, { id: "hatchback", name: "Hatchback", battery: ref("sensor.hatchback_battery"), range: ref("sensor.hatchback_range") }],
  rooms: [
    room("Living Room", "living_room", "sensor.living_temperature", "sensor.living_humidity", [control("Corner Lamp", "light.corner"), control("Bookshelf", "light.bookshelf"), control("Picture Light", "light.picture"), control("Reading Lamp", "light.reading_lamp"), control("Ceiling Fan", "fan.living"), control("Side Table", "switch.table", { details: [["sensor.table_power"]] }), control("Phone Charger", "switch.charger", { details: [["sensor.charger_power"]] })]),
    room("Kitchen", "kitchen", null, null, [control("Strip Light", "switch.kitchen", { light: true, details: [["sensor.kitchen_power"]] }), control("Worktop", "switch.worktop", { light: true })]),
    room("Hallway", "hallway", "sensor.hall_temperature", "climate.hall", [control("Central Heating", "climate.hall", { details: [["sensor.heating_status"]] }), control("Heating On / Off", "climate.hall", { style: "toggle" }), control("Early Heating", "input_boolean.early_heating"), control("Low Target", "number.low"), control("High Target", "number.high"), control("Stair Lights", "light.stairs", { style: "slider" }), control("Tablet Charger", "switch.tablet", { details: [["sensor.tablet_battery", "Tablet"]] })]),
    room("Bedroom", "bedroom", "sensor.bedroom_temperature", "sensor.bedroom_humidity", [control("Left Lamp", "light.left_lamp"), control("Right Lamp", "light.right_lamp"), control("Ceiling Fan", "fan.bedroom")]),
    room("Study", "study", "sensor.study_temperature", "sensor.study_humidity", []),
    room("Laundry", "laundry", "sensor.laundry_temperature", "sensor.laundry_humidity", [control("Dryer", "switch.dryer"), control("Dryer Timer", "input_boolean.dryer")]),
    room("Sun Room", "sun_room", "sensor.sun_room_temperature", "sensor.sun_room_humidity", []),
    room("Workshop", "workshop", "sensor.workshop_temperature", "sensor.workshop_humidity", [control("Light Bars", "light.workshop_bars", { style: "slider" }), control("Floor Lamp", "switch.floor_lamp", { light: true }), control("Bench Power", "switch.bench", { details: [["sensor.bench_power"]] }), control("Saw Power", "switch.saw", { details: [["sensor.saw_power"]] }), control("Heater", "climate.workshop_heater", { style: "toggle" }), control("Heater Target", "climate.workshop_heater")]),
    room("Garden", "garden", "sensor.garden_temperature", null, [control("Lights", "light.garden"), control("Sprinkler", "input_boolean.sprinkler")], "sensor.garden_light"),
  ],
  devices: [["car", "Car", "sensor.car_charger_power"], ["cabin", "Cabin heater", "sensor.cabin_heater_power"], ["desk", "Desk", "sensor.desk_power"], ["kitchen", "Kitchen lights", "sensor.kitchen_power"]].map(([id, name, power]) => ({ id, name, power: ref(power) })),
  water_price: 3.85, rate_limits: { low: null, high: null }, removed: [],
});

/** A cheap night and a dear day, as some tariffs are. */
export const CHEAP = (time) => { const t = new Date(time); const at = t.getUTCHours() * 60 + t.getUTCMinutes(); return at < 330 || at >= 1410; };
const NIGHT_CAR = [7, 0, 5, 7, 0, 0, 6, 3, 0, 7, 0, 5, 0, 7];

/** The recorder's own totals, made up so that they agree with each other. The car charges on some nights. */
function statistics({ start_time, end_time, statistic_ids, period }, { now, states, recorded = 14, two }) {
  const long = period === "hour" ? HOUR : 300_000;
  const today = new Date(now).setUTCHours(0, 0, 0, 0);
  const found = Object.fromEntries(statistic_ids.map((id) => [id, []]));
  const rateAt = (time) => (two && !CHEAP(time) ? 0.36 : two ? 0.1 : 0.27);
  for (let start = Math.max(Date.parse(start_time), now - recorded * 24 * HOUR); start + long <= Math.min(end_time ? Date.parse(end_time) : now, now); start += long) {
    const back = Math.round((today - new Date(start).setUTCHours(0, 0, 0, 0)) / (24 * HOUR));
    const hour = new Date(start).getUTCHours();
    const part = long / HOUR;
    const kw = { "sensor.car_charger_power": hour < 5 ? NIGHT_CAR[back] : 0, "sensor.cabin_heater_power": hour >= 8 && hour < 12 && back % 3 ? 0.9 : 0, "sensor.desk_power": hour > 8 && hour < 18 ? 0.09 : 0.01, "sensor.kitchen_power": hour > 16 ? 0.05 : 0 };
    const rest = hour > 6 && hour < 23 ? 0.42 : 0.17;
    const used = rest + Object.values(kw).reduce((a, b) => a + b, 0);
    const gas = [6, 7, 8, 17, 18, 19].includes(hour) ? 4 + (back % 4) : 0;
    const first = start === new Date(start).setUTCHours(0, 0, 0, 0);
    const change = { "sensor.electricity_used": used * part, "sensor.electricity_cost": used * part * rateAt(start) + (first ? 0.6 : 0), "sensor.gas_used": gas * part, "sensor.gas_cost": gas * part * 0.07 + (first ? 0.3 : 0), "sensor.meter": hour > 6 && hour < 22 ? 0.022 * part : 0 };
    const mean = { ...kw, "sensor.demand": used, "sensor.rate": rateAt(start) * 100 };
    for (const id of statistic_ids) if (states[id]) found[id].push({ start, end: start + long, ...(id in change ? { change: change[id] } : { mean: mean[id] ?? 0 }) });
  }
  return found;
}

/** A day in a room: warmer in the evening and in the morning, damper after a shower. The garden's sensor drops out for two hours. */
function dayOf(id, state, start, now) {
  const wave = (time) => {
    const hour = (time / HOUR) % 24;
    const near = (middle, width) => Math.exp(-(((((hour - middle + 36) % 24) - 12) ** 2) / width));
    const warm = near(19, 14) * 2.6 + near(7.5, 3) * 1.5;
    return { warm, damp: near(8, 1.6) * 9 - warm * 2.6 };
  };
  const last = wave(now);
  const rows = [];
  for (let time = start; time < now; time += 10 * 60_000) {
    const { warm, damp } = wave(time);
    const lost = id.startsWith("sensor.garden") && now - time > 9 * HOUR && now - time < 11 * HOUR;
    const t = (base) => Number((Number(base) + warm - last.warm).toFixed(1));
    const h = (base) => Number((Number(base) + damp - last.damp).toFixed(1));
    const { attributes } = state;
    rows.push({ lu: time / 1000, ...(lost ? { s: "unavailable" } : id.startsWith("climate.") ? { s: state.state, a: { current_temperature: t(attributes.current_temperature ?? 14), current_humidity: h(attributes.current_humidity ?? 58) } } : { s: String(id.includes("humidity") ? h(state.state) : t(state.state)) }) });
  }
  return rows;
}

const STYLES = { light: ["toggle", "slider"], fan: ["slider", "toggle"], switch: ["toggle"], input_boolean: ["toggle"], climate: ["target", "toggle"], number: ["target"], input_number: ["target"] };
const SLOT_DOMAINS = { weather: ["weather"], mode: ["input_select", "sensor"], climate: ["climate"], parcel_alert: ["binary_sensor", "input_boolean"], parcel_tap: ["input_boolean"], bin_alert: ["binary_sensor", "input_boolean"], rates_today: ["event", "sensor"], rates_tomorrow: ["event", "sensor"], water_problem: ["binary_sensor"], water_camera: ["camera"] };

/** The parts of Home Assistant the page uses, with a tiny copy of the server's layout rules. */
export class FakeHome {
  constructor({ now = Date.now(), family = FAMILY, admin = true, dark = false, missing = false, slow = 400, waterDays = 7, recorded = 14, two = false, blank = false, locale = {}, config = {} } = {}) {
    Object.assign(this, { now, admin, slow, waterDays, recorded, two, calls: [], pages: new Set(), subscribers: new Set(), revision: 1 });
    this.states = makeStates(now);
    this.layout = makeLayout(addPeople(this.states, family, now));
    if (blank) this.layout = { ...makeLayout([]), slots: Object.fromEntries(Object.keys(this.layout.slots).map((key) => [key, null])), places: [], cars: [], rooms: [], devices: [], water_price: null, rate_limits: { low: null, high: null } };
    this.locale = { language: "en-GB", number_format: "language", time_format: "language", first_weekday: "language", ...locale };
    this.config = { time_zone: ZONE, country: "GB", currency: "GBP", latitude: 51.5, longitude: -0.12, unit_system: { length: "km" }, ...config };
    if (two) this.twoPrices(now);
    if (missing) this.layout.rooms[3].controls.push(control("Bedside Light", "light.gone"));
    this.dark = dark;
    this.connected = true;
    this.connection = { addEventListener() {}, removeEventListener() {}, subscribeMessage: async (send) => { this.subscribers.add(send); setTimeout(() => send(this.view())); return async () => this.subscribers.delete(send); } };
    this.build();
  }
  /** A busy night with two prices a day: the car is charging. */
  twoPrices(now) {
    const today = new Date(now).setUTCHours(0, 0, 0, 0);
    const list = (day) => Array.from({ length: 48 }, (_, i) => ({ start: iso(today + day * 24 * HOUR + i * HOUR / 2), end: iso(today + day * 24 * HOUR + (i + 1) * HOUR / 2), value_inc_vat: CHEAP(today + i * HOUR / 2) ? 0.1 : 0.36 }));
    const set = (id, state, attributes = {}) => { this.states[id] = { ...this.states[id], state: String(state), attributes: { ...this.states[id].attributes, ...attributes } }; };
    set("event.today", iso(now), { rates: list(0) }); set("event.tomorrow", iso(now), { rates: list(1) });
    set("sensor.rate", CHEAP(now) ? 10 : 36);
    const ids = ["sensor.electricity_used", "sensor.electricity_cost", "sensor.gas_used", "sensor.gas_cost"];
    const rows = statistics({ start_time: iso(today), statistic_ids: ids, period: "5minute" }, this);
    const total = (id) => rows[id].reduce((sum, row) => sum + row.change, 0);
    set(ids[0], total(ids[0]).toFixed(3)); set(ids[1], total(ids[1]).toFixed(2), { standing_charge: 0.6 }); set(ids[2], (total(ids[2]) * 1000).toFixed(0)); set(ids[3], total(ids[3]).toFixed(2));
  }
  build() {
    this.hass = {
      states: this.states, connected: this.connected, connection: this.connection, user: this.user ??= { is_admin: this.admin }, entities: {}, config: this.config, locale: this.locale,
      themes: { darkMode: this.dark }, dockedSidebar: "docked", callService: (...call) => this.callService(...call), callWS: (message) => this.callWS(message),
    };
  }
  show(page) { this.pages.add(page); page.hass = this.hass; }
  publish() { this.build(); for (const page of this.pages) page.hass = this.hass; }
  set(id, state, attributes = {}) {
    this.states = { ...this.states, [id]: { ...this.states[id], state: String(state), attributes: { ...this.states[id].attributes, ...attributes }, last_changed: iso(Date.now()), last_updated: iso(Date.now()) } };
    this.publish();
  }
  async callService(domain, service, data) {
    this.calls.push([domain, service, data]);
    await new Promise((next) => setTimeout(next, this.slow));
    if (this.refuse) throw this.refuse;
    for (const id of [data.entity_id].flat()) {
      if (service === "turn_on") this.set(id, "on", data.brightness_pct ? { brightness: Math.round(data.brightness_pct * 2.55) } : {});
      if (service === "turn_off") this.set(id, "off");
      if (service === "set_percentage") this.set(id, data.percentage ? "on" : "off", { percentage: data.percentage });
      if (service === "set_temperature") this.set(id, this.states[id].state, { temperature: data.temperature });
      if (service === "set_hvac_mode") this.set(id, data.hvac_mode);
      if (service === "set_value") this.set(id, data.value);
    }
  }
  view() {
    const now = (link) => (link && this.states[link.entity_id] ? link.entity_id : null);
    const { theme, sections, slots, limits, household, places, people, cars, rooms, devices, water_price, rate_limits } = this.layout;
    return { revision: this.revision, version: "preview", problems: this.problems().length, layout: {
      theme, sections, slots: Object.fromEntries(Object.entries(slots).map(([key, link]) => [key, now(link)])), limits, household, places: places.map((place) => ({ zone: now(place.ref), name: place.name })),
      people: people.map((person) => ({ id: person.id, name: person.name, entity: now(person.ref), tracker: now(person.tracker) })).filter((person) => person.entity),
      cars: cars.map((car) => ({ ...car, battery: now(car.battery), range: now(car.range) })).filter((car) => car.battery || car.range),
      devices: devices.map((each) => ({ id: each.id, name: each.name, power: now(each.power) })).filter((each) => each.power), water_price, rate_limits,
      rooms: rooms.map((each) => ({ id: each.id, name: each.name, temperature: now(each.temperature), humidity: now(each.humidity), light_level: now(each.light_level),
        controls: each.controls.filter((one) => now(one.ref)).map((one) => ({ id: one.id, name: one.name, entity: now(one.ref), style: one.style, light: one.light, details: one.details.filter((d) => now(d.ref)).map((d) => ({ entity: now(d.ref), label: d.label })) })) })),
    } };
  }
  problems() {
    return this.layout.rooms.flatMap((each) => each.controls.filter((one) => !this.states[one.ref.entity_id]).map((one) => ({ kind: "control", room: each.id, id: one.id, key: "ref", entity_id: one.ref.entity_id, reason: "removed", about: { name: one.name, room: each.name } })));
  }
  async callWS(message) {
    await new Promise((next) => setTimeout(next, 50));
    if (message.type === "history/history_during_period" && !message.entity_ids.includes("sensor.meter")) {
      if (this.forgetful) throw { code: "unknown_error", message: "The recorder is busy" };
      return Object.fromEntries(message.entity_ids.map((id) => [id, dayOf(id, this.states[id], Date.parse(message.start_time), this.now)]));
    }
    if (message.type === "history/history_during_period") {
      const start = Date.parse(message.start_time);
      let total = 84.36;
      const rows = [];
      for (let day = 0; day < 7; day += 1) total -= start + day * DAY < this.now ? WATER[day] : 0;
      for (let day = 0; day < 7 && start + day * DAY < this.now; day += 1) {
        if (day >= 7 - this.waterDays) rows.push({ s: total.toFixed(3), lu: (start + day * DAY) / 1000 });
        total += WATER[day];
        const evening = start + day * DAY + 17 * HOUR;
        if (evening < this.now && day >= 7 - this.waterDays) rows.push({ s: total.toFixed(3), lu: evening / 1000 });
      }
      return { [message.entity_ids[0]]: rows };
    }
    if (message.type === "recorder/statistics_during_period") {
      if (this.forgetful) throw { code: "unknown_error", message: "The recorder is busy" };
      return statistics(message, this);
    }
    if (message.type === "house_lookout/edit") {
      const areas = [["workshop", "Workshop"], ["garden", "Garden"], ["study", "Study"], ["bedroom", "Bedroom"], ["sun_room", "Sun Room"], ["hallway", "Hallway"], ["kitchen", "Kitchen"], ["living_room", "Living Room"], ["laundry", "Laundry"]];
      return { revision: this.revision, layout: copy(this.layout), problems: this.problems(), control_styles: STYLES, slot_domains: Object.fromEntries(Object.keys(this.layout.slots).map((key) => [key, SLOT_DOMAINS[key] ?? ["sensor"]])),
        areas: areas.map(([area_id, name]) => ({ area_id, name, items: area_id === "living_room" ? [{ id: "e1", entity_id: "light.corner" }, { id: "e2", entity_id: "switch.fish_tank" }] : [] })) };
    }
    if (message.type === "house_lookout/save") {
      if (message.revision !== this.revision) throw { code: "conflict", message: "Someone else changed it" };
      this.layout = copy(message.layout);
      this.revision += 1;
      for (const send of this.subscribers) send(this.view());
      return { revision: this.revision };
    }
    throw { code: "unknown_command", message: "Not in the preview" };
  }
}
