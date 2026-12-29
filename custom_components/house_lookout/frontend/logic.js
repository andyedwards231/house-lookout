// House Lookout: works out what to say from Home Assistant's states. No drawing here.

/* ---------- Small helpers ---------- */

const ESCAPES = { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" };
export const esc = (value) => String(value ?? "").replace(/[&<>"']/g, (c) => ESCAPES[c]);

export const text = (value) => (typeof value === "string" && value.trim() ? value.trim() : null);

/** A real number, or null. Empty text and "unavailable" are never zero. */
export function num(value) {
  if (typeof value !== "number" && !text(value)) return null;
  const number = Number(value);
  return Number.isFinite(number) ? number : null;
}

export const domainOf = (id) => String(id ?? "").split(".")[0];
export const offline = (state) => !state || ["unavailable", "unknown"].includes(state.state);
const reading = (state) => (offline(state) ? null : num(state.state));
const sentence = (value) => value.charAt(0).toUpperCase() + value.slice(1).toLowerCase();
const plain = (value) => sentence(String(value).replaceAll("_", " "));
const signed = (value, digits) => value.toFixed(digits).replace(/^-(?=0(\.0*)?$)/, "").replace("-", "−");
const trimmed = (value) => signed(value, 1).replace(/\.0$/, "");

export const DASH = "–";
export const degrees = (value, digits = 1) => (value === null || value === undefined ? DASH : `${signed(value, digits)}°`);
export const pence = (value) => (value === null || value === undefined ? DASH : `${trimmed(value)}p`);
export const pounds = (value) => (value === null || value === undefined ? DASH : `${value < -0.004 ? "−" : ""}£${Math.abs(value).toFixed(2)}`);
export const money = (value) => (value !== null && value !== undefined && Math.abs(value) < 0.995 ? `${signed(value * 100, 0)}p` : pounds(value));
export const percent = (value) => (value === null || value === undefined ? DASH : `${Math.round(value)}%`);
export const volume = (value, unit = "m³", digits = 2) => (value === null || value === undefined ? DASH : `${signed(value, digits)} ${unit}`);
export function watts(value, unit = "W") {
  if (value === null || value === undefined) return DASH;
  const power = unit === "kW" ? value * 1000 : value;
  return Math.abs(power) >= 1000 ? `${signed(power / 1000, 1)} kW` : `${signed(power, 0)} W`;
}

export const stateOf = (hass, id) => (id ? hass.states[id] : undefined);
export const nameOf = (hass, id) => text(hass.states[id]?.attributes?.friendly_name) ?? humanise(id);
export const humanise = (id) => plain(String(id ?? "").split(".").pop());

/** Only pictures from Home Assistant itself, or from a secure address. */
export function safePicture(value, hass) {
  const url = text(value);
  if (!url || /[\s\\]/.test(url)) return null;
  if (url.startsWith("/") && !url.startsWith("//")) return typeof hass?.hassUrl === "function" ? hass.hassUrl(url) : url;
  try {
    const parsed = new URL(url);
    return parsed.protocol === "https:" && !parsed.username && !parsed.password ? parsed.href : null;
  } catch {
    return null;
  }
}

/* ---------- Time, always in Home Assistant's own time zone ---------- */

export const MINUTE = 60_000;
export const HOUR = 60 * MINUTE;
export const DAY = 24 * HOUR;
const WEEKDAYS = ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"];
const LONG_DAYS = ["Sunday", "Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday"];
const MONTHS = ["January", "February", "March", "April", "May", "June", "July", "August", "September", "October", "November", "December"];

const clocks = new Map();
export function zoned(time, zone) {
  if (!clocks.has(zone)) {
    const options = { hourCycle: "h23", year: "numeric", month: "numeric", day: "numeric", hour: "numeric", minute: "numeric", second: "numeric" };
    let format;
    try { format = new Intl.DateTimeFormat("en-GB", { ...options, timeZone: zone }); }
    catch { format = new Intl.DateTimeFormat("en-GB", options); }
    clocks.set(zone, format);
  }
  const parts = {};
  for (const { type, value } of clocks.get(zone).formatToParts(time)) parts[type] = Number(value);
  const { year, month, day, hour, minute, second } = parts;
  return { year, month, day, hour, minute, second, weekday: new Date(Date.UTC(year, month - 1, day)).getUTCDay() };
}

/** The moment a wall clock in the zone shows this date and hour. Days may overflow. */
export function moment(year, month, day, hour, zone) {
  const wanted = Date.UTC(year, month - 1, day, hour);
  let time = wanted;
  for (let i = 0; i < 2; i += 1) {
    const at = zoned(time, zone);
    time += wanted - Date.UTC(at.year, at.month - 1, at.day, at.hour, at.minute, at.second);
  }
  return time;
}

export function startOfDay(time, zone, days = 0) {
  const { year, month, day } = zoned(time, zone);
  return moment(year, month, day + days, 0, zone);
}

export function clock(time, zone) {
  const { hour, minute } = zoned(time, zone);
  return `${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}`;
}

export function longDate(time, zone) {
  const { weekday, day, month } = zoned(time, zone);
  return `${LONG_DAYS[weekday]} ${day} ${MONTHS[month - 1]}`;
}

/** A time today, a weekday within a week, then a date. */
export function when(time, now, zone) {
  if (time === null || time === undefined) return "";
  if (time >= startOfDay(now, zone)) return clock(time, zone);
  const { weekday, day, month } = zoned(time, zone);
  return time >= startOfDay(now, zone, -6) ? WEEKDAYS[weekday] : `${day} ${MONTHS[month - 1].slice(0, 3)}`;
}

/** Labels at midnight, 06:00, noon and 18:00 along a chart. */
export function hourMarks(start, end, zone) {
  const { year, month, day } = zoned(start, zone);
  const marks = [];
  for (let days = 0; days < 3; days += 1) {
    for (const hour of [0, 6, 12, 18]) {
      const time = moment(year, month, day + days, hour, zone);
      const label = { 0: "Midnight", 12: "Noon" }[hour] ?? `${String(hour).padStart(2, "0")}:00`;
      if (time >= start && time <= end) marks.push({ at: (time - start) / (end - start), label });
    }
  }
  return marks;
}

export const timeOf = (value) => {
  const time = text(value) ? Date.parse(value) : NaN;
  return Number.isFinite(time) ? time : null;
};

/* ---------- Weather and the status row ---------- */

const WEATHER = {
  "clear-night": "clear", partlycloudy: "partly cloudy", "lightning-rainy": "thunder and rain", lightning: "thunder",
  "snowy-rainy": "sleet", "windy-variant": "windy", exceptional: "severe weather", hail: "hail", pouring: "heavy rain",
  rainy: "rain", snowy: "snow", fog: "fog",
};
const TO_MPH = { mph: 1, "km/h": 1 / 1.609344, "m/s": 2.2369363, kn: 1.1507794, "ft/s": 0.6818182 };

export function weatherLine(state) {
  if (offline(state)) return "Weather offline";
  const { temperature, wind_speed: wind, wind_speed_unit: unit } = state.attributes;
  const parts = [];
  if (num(temperature) !== null) parts.push(degrees(num(temperature), 0));
  parts.push(WEATHER[state.state] ?? state.state.replaceAll("-", " "));
  if (num(wind) !== null && TO_MPH[unit]) parts.push(`wind ${Math.round(num(wind) * TO_MPH[unit])} mph`);
  return parts.join(", ");
}

export const HEATING = {
  high: "High", low: "Low", pre_heating: "Pre-heating", away: "Away", off: "Off", heat_blast: "Heat blast", manual_override: "Set by hand",
};

export function heatingText(status, climate) {
  if (offline(climate)) return "Offline";
  if (climate.state === "off") return "Off";
  const target = num(climate.attributes.temperature);
  const mode = offline(status) ? plain(climate.state) : HEATING[status.state] ?? plain(status.state);
  return target === null ? mode : `${mode}, ${degrees(target)}`;
}

export function rateNow(state, slots = [], now = 0) {
  const value = reading(state);
  if (value !== null) return /^(GBP|£)/.test(state.attributes.unit_of_measurement ?? "") ? value * 100 : value;
  const slot = slots.find((s) => s.start <= now && s.end > now);
  return slot ? slot.price : null;
}

export function statusItems(hass, slots, prices, now) {
  const at = (key) => stateOf(hass, slots[key]);
  const items = [];
  const add = (key, label, value, hot = false) => { if (slots[key]) items.push({ key, label, value, hot }); };
  add("mode", "Mode", offline(at("mode")) ? "Offline" : at("mode").state);
  const rate = rateNow(at("rate"), prices, now);
  if (slots.rate || prices.length) items.push({ key: "rate", label: "Electricity rate", value: rate === null ? "Offline" : pence(rate), hot: false });
  const demand = reading(at("demand"));
  add("demand", "Using now", demand === null ? "Offline" : watts(demand, at("demand").attributes.unit_of_measurement));
  add("climate", "Heating", heatingText(at("heating_status"), at("climate")));
  add("parcel", "Parcel box", offline(at("parcel")) ? "Offline" : sentence(at("parcel").state), at("parcel_alert")?.state === "on" && !offline(at("parcel")));
  add("bin", "Next bin", binText(at("bin"), at("bin_when")), at("bin_alert")?.state === "on" && !offline(at("bin")));
  return items;
}

const NOTHING_DUE = /^(no\b|none\b|nothing\b)/i;
export function binText(bin, days) {
  if (offline(bin)) return "Offline";
  if (NOTHING_DUE.test(bin.state)) return "No date found";
  return offline(days) || NOTHING_DUE.test(days.state) || days.state === bin.state ? bin.state : `${bin.state}, ${days.state}`;
}

/* ---------- Rooms and their controls ---------- */

export function roomReading(hass, id, key) {
  const state = stateOf(hass, id);
  if (offline(state)) return null;
  if (domainOf(id) === "climate") return num(state.attributes[key === "humidity" ? "current_humidity" : "current_temperature"]);
  return num(state.state);
}

const FAN_SPEED = 1;
const DIMMABLE = (state) => (state.attributes.supported_color_modes ?? []).some((mode) => !["onoff", "unknown"].includes(mode));

function kindOf(control, state) {
  if (control.style !== "slider" || !state) return control.style;
  const slides = domainOf(control.entity) === "fan" ? (state.attributes.supported_features ?? 0) & FAN_SPEED : DIMMABLE(state);
  return slides || offline(state) ? "slider" : "toggle";
}

export const isOn = (state) => !offline(state) && (domainOf(state.entity_id) === "climate" ? state.state !== "off" : state.state === "on");

export function detailText(hass, detail) {
  const state = stateOf(hass, detail.entity);
  const label = text(detail.label);
  if (offline(state)) return label ? `${label} offline` : null;
  const unit = state.attributes.unit_of_measurement;
  const value = num(state.state);
  if (value === null) return label ? `${label}: ${plain(state.state)}` : HEATING[state.state] ?? plain(state.state);
  const shown = ["W", "kW"].includes(unit) ? watts(value, unit) : unit === "%" ? percent(value) : unit === "°C" ? degrees(value) : `${trimmed(value)}${unit ? ` ${unit}` : ""}`;
  if (label) return `${label} at ${shown}`;
  return state.attributes.device_class === "battery" ? `${shown} battery` : shown;
}

/** Everything a control's tile says. Offline is never shown as off or as zero. */
export function controlView(hass, control, now, zone) {
  const state = stateOf(hass, control.entity);
  const domain = domainOf(control.entity);
  const kind = kindOf(control, state);
  const view = { id: control.id, entity: control.entity, domain, kind, name: control.name ?? nameOf(hass, control.entity), light: control.light, offline: offline(state), on: false };
  if (view.offline) return { ...view, sub: "Not responding" };
  view.on = isOn(state);
  const details = control.details.map((detail) => detailText(hass, detail)).filter(Boolean);
  if (kind === "target") {
    const climate = domain === "climate";
    const { attributes } = state;
    view.value = climate ? num(attributes.temperature) : num(state.state);
    view.min = num(climate ? attributes.min_temp : attributes.min) ?? (climate ? 5 : 0);
    view.max = num(climate ? attributes.max_temp : attributes.max) ?? (climate ? 35 : 100);
    view.step = num(climate ? attributes.target_temp_step : attributes.step) || (climate ? 0.5 : 1);
    const unit = climate ? "°C" : attributes.unit_of_measurement;
    view.show = (value) => (value === null ? DASH : ["°C", "°F"].includes(unit) ? degrees(value) : `${trimmed(value)}${unit ? ` ${unit}` : ""}`);
    view.sub = details.join(", ") || (climate ? plain(state.state) : "");
    return view;
  }
  if (kind === "slider") {
    const level = domain === "fan" ? num(state.attributes.percentage) : num(state.attributes.brightness) === null ? null : (num(state.attributes.brightness) / 255) * 100;
    view.level = view.on ? Math.max(1, Math.round(level ?? 100)) : 0;
    view.step = domain === "fan" ? num(state.attributes.percentage_step) || 1 : 1;
    view.sub = [...details, view.on ? percent(view.level) : "Off"].join(", ");
    return view;
  }
  if (domain === "climate") view.sub = [...details, plain(state.state)].join(", ");
  else if (view.on) {
    const since = timeOf(state.last_changed);
    view.sub = [...details, since === null ? "on" : `on since ${when(since, now, zone)}`].join(", ");
    view.sub = view.sub.charAt(0).toUpperCase() + view.sub.slice(1);
  } else view.sub = details.join(", ") || "Off";
  return view;
}

/** The nearest speed the fan really has. */
export const snap = (level, step) => (level <= 0 ? 0 : Math.min(100, Math.round(Math.max(1, Math.round(level / step)) * step)));

export function lightsOn(hass, rooms) {
  const lights = rooms.flatMap((room) => room.controls).filter((control) => control.light && isOn(stateOf(hass, control.entity)));
  return [...new Set(lights.map((control) => control.entity))];
}

export function roomView(hass, room) {
  const on = lightsOn(hass, [room]).length;
  const dead = room.controls.find((control) => offline(stateOf(hass, control.entity)));
  const humidity = roomReading(hass, room.humidity, "humidity");
  const sensor = room.temperature && offline(stateOf(hass, room.temperature));
  const lightLevel = roomReading(hass, room.light_level, "light_level");
  const say = on ? `${on} light${on > 1 ? "s" : ""} on`
    : dead ? `${dead.name ?? nameOf(hass, dead.entity)} offline`
    : sensor ? "Sensor offline"
    : humidity !== null ? `${percent(humidity)} humidity`
    : room.controls.some((control) => control.light) ? "Lights off" : "";
  return {
    id: room.id, name: room.name, lit: on > 0, say, temperature: roomReading(hass, room.temperature, "temperature"), hasSensor: Boolean(room.temperature),
    air: humidity !== null ? `${percent(humidity)} humidity` : lightLevel !== null ? `Light level ${trimmed(lightLevel)} lx` : room.temperature ? "" : "No temperature sensor",
  };
}

/** The service call behind a tap, or null when there is nothing sensible to send. */
export function command(view, want, state) {
  const { domain, entity } = view;
  const data = { entity_id: entity };
  if (view.kind === "target") {
    return domain === "climate" ? ["climate", "set_temperature", { ...data, temperature: want }] : [domain, "set_value", { ...data, value: want }];
  }
  if (view.kind === "slider" && want > 0) {
    return domain === "fan" ? ["fan", "set_percentage", { ...data, percentage: want }] : ["light", "turn_on", { ...data, brightness_pct: want }];
  }
  if (domain === "climate") {
    const modes = state?.attributes?.hvac_modes ?? [];
    const mode = want ? ["heat", "heat_cool", "auto"].find((m) => modes.includes(m)) ?? modes.find((m) => m !== "off") : "off";
    return mode && (mode !== "off" || modes.includes("off")) ? ["climate", "set_hvac_mode", { ...data, hvac_mode: mode }] : null;
  }
  return [domain, want ? "turn_on" : "turn_off", data];
}

/* ---------- People ---------- */

const life360 = (hass, id) => domainOf(id) === "device_tracker"
  && (hass.entities?.[id]?.platform ? hass.entities[id].platform === "life360"
    : hass.states[id]?.attributes?.attribution === "Data provided by life360.com" || id.startsWith("device_tracker.life360_"));

function trackerFor(hass, person) {
  if (person.tracker) return person.tracker;
  if (domainOf(person.entity) === "device_tracker") return person.entity;
  const attributes = hass.states[person.entity]?.attributes;
  if (life360(hass, attributes?.source)) return attributes.source;
  const linked = (Array.isArray(attributes?.device_trackers) ? attributes.device_trackers : []).filter((id) => life360(hass, id));
  return linked.length === 1 ? linked[0] : null;
}

const present = (state) => Boolean(state) && !offline(state) && Boolean(text(state.state)) && !state.attributes?.restored;
const recent = (value, now) => {
  const time = timeOf(value);
  return time !== null && time > 0 && time <= now + 30_000 ? Math.min(time, now) : null;
};

const NOWHERE = ["not_home", "away", "driving", "moving"];
function placeName(hass, state, places) {
  const value = state.state;
  const inside = (Array.isArray(state.attributes.in_zones) ? state.attributes.in_zones : []).filter((id) => typeof id === "string");
  if (NOWHERE.includes(value.toLowerCase())) return null;
  const same = (id) => id === value.toLowerCase() || id === `zone.${value.toLowerCase()}` || text(hass.states[id]?.attributes?.friendly_name) === value;
  const zone = inside.find(same) ?? places.map((place) => place.zone).find(same);
  const chosen = places.find((place) => place.zone === zone)?.name;
  if (chosen) return chosen;
  return value.toLowerCase() === "home" ? "Home" : (zone && text(hass.states[zone]?.attributes?.friendly_name)) || value;
}

function speedOf(hass, attributes, fromLife360) {
  const speed = num(attributes.speed);
  if (speed === null || speed < 0) return null;
  // Life360 reports km/h when Home Assistant uses kilometres, and mph otherwise.
  const length = hass.config?.unit_system?.length;
  const unit = attributes.speed_unit ?? (fromLife360 ? { km: "km/h", mi: "mph" }[length] : null);
  return TO_MPH[unit] ? Math.round(speed * TO_MPH[unit]) : null;
}

export const STALE_MINUTES = 120;

export function readPerson(hass, person, places, now) {
  const own = hass.states[person.entity];
  const trackerId = trackerFor(hass, person);
  const tracker = hass.states[trackerId];
  const fromLife360 = Boolean(trackerId) && life360(hass, trackerId);
  const trackerSeen = present(tracker)
    ? recent(tracker.attributes.last_seen, now) ?? (fromLife360 ? null : recent(tracker.last_updated, now)) : null;
  const sourceId = text(own?.attributes?.source);
  const source = hass.states[sourceId];
  const alone = domainOf(person.entity) === "person" && present(own)
    && (!sourceId || (sourceId !== trackerId && !life360(hass, sourceId) && present(source)));
  let personSeen = alone ? recent(own.last_updated, now) : null;
  if (personSeen !== null && source) {
    // A person can be published again after a restart while its reading is older.
    const sourceSeen = recent(source.attributes.last_seen ?? source.last_updated, now);
    personSeen = sourceSeen === null ? null : Math.min(personSeen, sourceSeen);
  }
  const friendly = text(own?.attributes?.friendly_name) ?? text(tracker?.attributes?.friendly_name);
  const name = text(person.name) ?? friendly?.replace(/^Life360\s+/i, "") ?? humanise(person.entity);
  const result = {
    id: person.id, name, initial: (Array.from(name)[0] ?? "?").toLocaleUpperCase("en-GB"), entity: person.entity, tracker: trackerId,
    pictures: [own?.attributes?.entity_picture, tracker?.attributes?.entity_picture].map((url) => safePicture(url, hass)).filter(Boolean),
    kind: "missing", place: null, since: null, seen: trackerSeen ?? personSeen, speed: null, battery: null, charging: false,
  };
  const state = trackerSeen !== null ? tracker : personSeen !== null ? own : null;
  if (!state) return result;
  const { attributes } = state;
  if (trackerSeen !== null) {
    const battery = num(attributes.battery_level);
    result.battery = battery !== null && battery >= 0 && battery <= 100 ? Math.round(battery) : null;
    result.charging = attributes.battery_charging === true;
  }
  const driving = state.state.toLowerCase() === "driving" || (trackerSeen !== null && attributes.driving === true);
  const named = trackerSeen === null ? null : (Array.isArray(attributes.place) ? attributes.place : [attributes.place]).map(text).find(Boolean);
  const zone = placeName(hass, state, places);
  // Life360 adds the circle's name in brackets.
  result.place = zone ?? named?.replace(/\s*\([^()]*(\([^()]*\))?[^()]*\)$/, "").trim() ?? null;
  if (now - result.seen >= STALE_MINUTES * MINUTE) {
    if (driving && !zone) result.place = null;
    return { ...result, kind: "stale" };
  }
  if (driving) return { ...result, kind: "driving", place: null, speed: trackerSeen === null ? null : speedOf(hass, attributes, fromLife360) };
  if (!result.place) return { ...result, kind: "away" };
  // A restart makes the last change look recent, so take the earlier of the two.
  const times = [zone ? recent(state.last_changed, now) : null, recent(attributes.at_loc_since, now)].filter((time) => time !== null && time <= result.seen + 30_000);
  result.since = times.length ? Math.min(...times) : null;
  return { ...result, kind: "place" };
}

const GROUPS = { driving: ["Driving", 0], place: [null, 1], away: ["Out", 2], stale: ["Last seen", 3], missing: ["No location", 4] };

/** People by place: whoever is driving first, then the fullest place. */
export function groupPeople(people) {
  const groups = new Map();
  for (const person of people) {
    const [fixed, rank] = GROUPS[person.kind];
    const title = fixed ?? person.place;
    const key = `${rank}:${title.toLowerCase()}`;
    if (!groups.has(key)) groups.set(key, { key, title, kind: person.kind, rank, people: [] });
    groups.get(key).people.push(person);
  }
  return [...groups.values()].sort((a, b) => a.rank - b.rank || b.people.length - a.people.length);
}

/** Lay groups out in rows of up to four faces. A bigger group has its own rows. */
export function packRows(groups, most = 4) {
  const rows = [];
  for (const group of groups) {
    const size = Math.min(most, group.people.length);
    const row = rows.find((r) => r.size + size <= most);
    if (row) { row.size += size; row.groups.push(group); } else rows.push({ size, groups: [group] });
  }
  return rows;
}

export const faceLines = (rows, most = 4) => rows.reduce((sum, row) => sum + Math.max(...row.groups.map((g) => Math.ceil(g.people.length / (g.people.length > most ? 5 : most)))), 0);

export function personNote(person, now, zone) {
  if (person.kind === "driving") return person.speed === null ? "No speed" : `${person.speed} mph`;
  if (person.kind === "stale") return when(person.seen, now, zone);
  return person.kind === "place" ? when(person.since, now, zone) : "";
}

/* ---------- Electricity prices ---------- */

/** The next 24 hours of prices in pence, from today's and tomorrow's lists together. */
export function priceSlots(states, now) {
  const found = new Map();
  for (const state of states) {
    if (offline(state) || !Array.isArray(state.attributes.rates)) continue;
    for (const rate of state.attributes.rates) {
      const [start, end, value] = [timeOf(rate?.start), timeOf(rate?.end), num(rate?.value_inc_vat)];
      if (start === null || end === null || value === null || end <= start) continue;
      if (end > now && start < now + DAY) found.set(start, { start, end, price: Math.round(value * 1e4) / 100 });
    }
  }
  return [...found.values()].sort((a, b) => a.start - b.start);
}

export function nextRate(slots, now) {
  const index = slots.findIndex((slot) => slot.start <= now && slot.end > now);
  return slots[index + 1] && slots[index + 1].start >= now ? slots[index + 1] : null;
}

/** When electricity is free or pays, or else when it is cheapest. */
export function priceNote(slots, now, zone) {
  const first = slots.findIndex((slot) => slot.price <= 0);
  if (first >= 0) {
    let last = first;
    while (slots[last + 1] && slots[last + 1].price <= 0 && slots[last + 1].start === slots[last].end) last += 1;
    const until = clock(slots[last].end, zone);
    return slots[first].start <= now ? `Free or paid until ${until}` : `Free or paid, ${clock(slots[first].start, zone)} to ${until}`;
  }
  if (slots.length < 2) return "";
  const cheapest = slots.reduce((best, slot) => (slot.price < best.price ? slot : best));
  return cheapest.start <= now ? `Cheapest now, ${pence(cheapest.price)}` : `Cheapest at ${clock(cheapest.start, zone)}, ${pence(cheapest.price)}`;
}

/** Bars as percentages of the chart, with room below zero only when it is needed. */
export function priceBars(slots, now) {
  if (!slots.length) return null;
  const start = Math.min(slots[0].start, now);
  const end = start + DAY;
  const high = Math.max(5, ...slots.map((slot) => slot.price)) * 1.04;
  const low = Math.min(0, ...slots.map((slot) => slot.price));
  const y = (price) => ((high - price) / (high - low)) * 100;
  return {
    start, end, until: Math.min(end, slots.at(-1).end),
    bars: slots.filter((slot) => slot.start < end).map((slot) => ({
      left: ((slot.start - start) / DAY) * 100, width: ((Math.min(slot.end, end) - slot.start) / DAY) * 100,
      top: Math.min(y(slot.price), y(0)), height: Math.abs(y(slot.price) - y(0)),
      tone: slot.price <= 0 ? "free" : slot.price > 20 ? "high" : "mid",
    })),
  };
}

/* ---------- Heating forecast ---------- */

export function forecast(state, now, zone) {
  const list = offline(state) || !Array.isArray(state.attributes.forecast) ? [] : state.attributes.forecast;
  const points = list.map((row) => ({ time: timeOf(row?.datetime), hall: num(row?.temperature), outside: num(row?.outdoor_temperature), target: num(row?.target_temperature) }))
    .filter((point) => point.time !== null && point.hall !== null && point.time >= now - 15 * MINUTE && point.time <= now + DAY)
    .sort((a, b) => a.time - b.time);
  if (points.length < 2) return null;
  const night = points.filter(({ time }) => { const { hour } = zoned(time, zone); return hour >= 22 || hour < 7; });
  const every = Math.max(1, Math.ceil(points.length / 72));
  const kept = points.filter((_, i) => i % every === 0 || i === points.length - 1);
  const values = kept.flatMap(({ hall, outside, target }) => [hall, outside, target]).filter((value) => value !== null);
  return {
    points: kept, start: kept[0].time, end: kept.at(-1).time, overnight: night.length ? Math.min(...night.map((point) => point.hall)) : null,
    low: Math.min(...values) - 1, high: Math.max(...values) + 1.5,
  };
}

/* ---------- Water ---------- */

export const weekStart = (now, zone) => startOfDay(now, zone, -((zoned(now, zone).weekday + 6) % 7));

export const historyPoints = (rows) => (rows ?? [])
  .map((row) => ({ value: num(row.s ?? row.state), time: num(row.lu) !== null ? row.lu * 1000 : num(row.lc) !== null ? row.lc * 1000 : timeOf(row.last_updated ?? row.last_changed) }))
  .filter((point) => point.value !== null && point.time !== null)
  .sort((a, b) => a.time - b.time);

/** Water used each day this week. A day without history is null, never zero. */
export function waterWeek(points, current, now, zone) {
  const monday = weekStart(now, zone);
  const today = startOfDay(now, zone);
  const days = Array.from({ length: 7 }, (_, i) => {
    const start = startOfDay(monday, zone, i);
    return { label: WEEKDAYS[(i + 1) % 7], start, end: startOfDay(monday, zone, i + 1), today: start === today, future: start > now, value: null };
  });
  let all = points ? [...points] : [];
  if (points && current !== null) all.push({ value: current, time: now });
  if (all.length < 2) return { days, today: null, week: null };
  const [first, last] = [all[0].value, all.at(-1).value];
  const replaced = last < first;
  if (!replaced) {
    // A misread digit must not count as water used.
    const slack = Math.max(0.001, (last - first) * 0.05);
    all = all.filter((point, i) => i === 0 || i === all.length - 1 || (point.value >= first - slack && point.value <= last + slack));
  }
  const at = (time) => all.findLast((point) => point.time <= time)?.value ?? null;
  for (const day of days) {
    if (day.future) continue;
    const [from, to] = [at(day.start), at(Math.min(day.end, now))];
    if (from === null || to === null) continue;
    if (!replaced) day.value = Math.max(0, to - from);
    else {
      const inside = [from, ...all.filter((point) => point.time > day.start && point.time <= Math.min(day.end, now)).map((point) => point.value)];
      day.value = inside.slice(1).reduce((sum, value, i) => sum + Math.max(0, value - inside[i]), 0);
    }
  }
  const past = days.filter((day) => !day.future);
  return {
    days, today: past.at(-1).value,
    week: past.some((day) => day.value === null) ? null : past.reduce((sum, day) => sum + day.value, 0),
  };
}

const METER_LATE = 30 * MINUTE;
export function waterStatus(hass, slots, now, zone) {
  const [meter, problem, flowState, stamp] = ["water_meter", "water_problem", "water_flow", "water_time"].map((key) => stateOf(hass, slots[key]));
  const flow = reading(flowState);
  const read = slots.water_time ? (offline(stamp) ? null : recent(stamp.state, now)) : recent(meter?.last_reported ?? meter?.last_updated, now);
  const base = { flow, flowUnit: flowState?.attributes?.unit_of_measurement ?? "m³/h", value: reading(meter), unit: meter?.attributes?.unit_of_measurement ?? "m³", read };
  if (base.value === null) return { ...base, flow: null, short: "Meter offline", long: "The meter is offline", warn: true };
  if (problem?.state === "on") return { ...base, short: "Check the meter", long: "The meter reports a problem", warn: true };
  if (read === null) return { ...base, short: "Reading time not known", long: "Reading time not known", warn: true };
  if (now - read >= METER_LATE) return { ...base, flow: null, short: `Not read since ${when(read, now, zone)}`, long: `Not read since ${when(read, now, zone)}`, warn: true };
  const fine = slots.water_problem && offline(problem) ? "status not known" : "meter OK";
  return {
    ...base, warn: false,
    short: flow === null ? fine.charAt(0).toUpperCase() + fine.slice(1) : `${flow > 0 ? "Running" : "Not running"}, ${fine}`,
    long: `Meter read at ${clock(read, zone)}, ${slots.water_problem && offline(problem) ? "status not known" : "no problems"}`,
  };
}

/* ---------- Cars, colours and where cards go ---------- */

export function carView(hass, car) {
  const [battery, range] = [stateOf(hass, car.battery), stateOf(hass, car.range)];
  const miles = reading(range);
  const unit = range?.attributes?.unit_of_measurement;
  return {
    name: car.name, battery: reading(battery), offline: Boolean(car.battery) && reading(battery) === null,
    range: miles === null ? null : `${Math.round(unit === "km" ? miles / 1.609344 : miles)} mi`,
  };
}

export function isDark(hass, theme) {
  if (theme === "light" || theme === "dark") return theme === "dark";
  const sun = hass.states["sun.sun"];
  if (theme === "auto" && !offline(sun)) return sun.state === "below_horizon";
  return Boolean(hass.themes?.darkMode);
}

const WIDE = { rooms: true, forecast: true };
const WEIGHT = { household: 3, energy: 2, water: 2, cars: 1 };

/** Place the chosen sections: wide ones in the middle, the rest balanced at the sides. */
export function arrange(sections) {
  const shown = sections.filter((section) => section.visible).map((section) => section.key);
  const others = shown.filter((key) => key !== "status");
  const middle = others.filter((key) => WIDE[key]);
  const sides = [{ keys: [], weight: 0 }, { keys: [], weight: 0 }];
  for (const key of others.filter((k) => !WIDE[k])) {
    const side = sides[1].weight < sides[0].weight ? sides[1] : sides[0];
    side.keys.push(key);
    side.weight += WEIGHT[key];
  }
  const place = shown.indexOf("status");
  return { status: place < 0 ? null : place <= others.length / 2 ? "top" : "bottom", left: sides[0].keys, middle, right: sides[1].keys };
}

/** Every entity whose state changes what is drawn. */
export function watched(hass, layout) {
  const ids = new Set(["sun.sun"]);
  const add = (...list) => list.forEach((id) => { if (id) ids.add(id); });
  add(...Object.values(layout.slots), ...layout.places.map((place) => place.zone));
  for (const person of layout.people) add(person.entity, person.tracker, trackerFor(hass, person), hass.states[person.entity]?.attributes?.source);
  for (const car of layout.cars) add(car.battery, car.range);
  for (const room of layout.rooms) {
    add(room.temperature, room.humidity, room.light_level);
    for (const control of room.controls) add(control.entity, ...control.details.map((detail) => detail.entity));
  }
  return ids;
}
