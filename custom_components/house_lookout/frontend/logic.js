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
export const reading = (state) => (offline(state) ? null : num(state.state));
const sentence = (value) => value.charAt(0).toUpperCase() + value.slice(1).toLowerCase();
const plain = (value) => sentence(String(value).replaceAll("_", " "));

/* ---------- The home's own language, money and units ---------- */

const MINOR = { GBP: "p", EUR: "c", USD: "¢", CAD: "¢", AUD: "c", NZD: "c", ZAR: "c", DKK: " øre", SEK: " öre", NOK: " øre", CHF: " Rp.", PLN: " gr" };
const SIGNS = { "£": "GBP", "€": "EUR" };
const NUMBERS = { comma_decimal: "en-US", decimal_comma: "de", space_comma: "fr", quote_decimal: "de-CH", none: "en-US" };
const FIRST_DAYS = ["sunday", "monday", "tuesday", "wednesday", "thursday", "friday", "saturday"];

function localeFor(language, country) {
  try {
    const found = new Intl.Locale(language || "en-GB");
    return found.region || !country ? found : new Intl.Locale(found.toString(), { region: country });
  } catch { return new Intl.Locale("en-GB"); }
}

function describe(locale = {}, config = {}, units = []) {
  const found = localeFor(locale.language, config.country);
  const tag = found.toString();
  const uk = (config.country ?? found.region) === "GB";
  const numbers = locale.number_format === "system" ? undefined : NUMBERS[locale.number_format] ?? localeFor(locale.language).toString();
  const named = units.map((unit) => String(unit ?? "").split("/")[0].trim()).map((head) => SIGNS[head] ?? (/^[A-Z]{3}$/.test(head) ? head : null)).find(Boolean);
  const currency = named ?? config.currency ?? null;
  const format = (digits) => new Intl.NumberFormat(numbers, { style: "currency", currency, currencyDisplay: "narrowSymbol", useGrouping: false, ...(digits === undefined ? {} : { minimumFractionDigits: digits, maximumFractionDigits: digits }) });
  let usual = null;
  try { usual = format(); } catch { /* No currency that anyone knows. */ }
  const hours = { 12: true, 24: false }[locale.time_format];
  const day = FIRST_DAYS.indexOf(locale.first_weekday);
  return {
    tag, currency, usual, format,
    british: found.language === "en" && found.region === "GB",
    // The United Kingdom drives in miles, even with everything else in metric.
    uk, miles: uk || config.unit_system?.length === "mi",
    point: new Intl.NumberFormat(numbers).formatToParts(1.5).find((part) => part.type === "decimal").value,
    minor: currency === "EUR" && ["de", "nl"].includes(found.language) ? " ct" : MINOR[currency] ?? null,
    digits: usual?.resolvedOptions().maximumFractionDigits ?? 2, symbol: usual?.formatToParts(1).find((part) => part.type === "currency")?.value,
    twelve: hours ?? new Intl.DateTimeFormat(locale.time_format === "system" ? undefined : tag, { hour: "numeric" }).resolvedOptions().hour12,
    firstDay: day >= 0 ? day : (found.getWeekInfo?.() ?? found.weekInfo ?? { firstDay: 1 }).firstDay % 7,
  };
}

let home = describe();
let homeKey = "";

/** Follow the language, number and time settings of whoever is looking, and the home's currency and units. */
export function useHome(hass, layout) {
  const { locale, config } = hass ?? {};
  // The sensors know what money they are in, even when Home Assistant's currency was never set.
  const units = ["rate", "cost_electricity", "cost_gas", "rates_today"].map((key) => hass?.states?.[layout?.slots[key]]?.attributes?.unit_of_measurement);
  const key = JSON.stringify([locale, config?.country, config?.currency, config?.unit_system?.length, units]);
  if (key === homeKey) return;
  homeKey = key;
  home = describe(locale, config, units);
}

export const currencyNow = () => home.currency;
/** What prices are typed and shown in, such as p. */
export const priceUnit = () => home.minor?.trim() ?? home.currency;

/** A number with a proper minus sign and the reader's decimal point. "-0.0" is just zero. */
const write = (number) => number.replace(/^-(?=0(\.0*)?$)/, "").replace("-", "−").replace(".", home.point);
const signed = (value, digits) => write(value.toFixed(digits));
/** Up to so many decimal places, without zeros at the end. */
const trimmed = (value, digits = 1) => write(String(Number(value.toFixed(digits))));

export const DASH = "–";
const missing = (value) => value === null || value === undefined;
export const decimal = (value, digits) => (missing(value) ? DASH : signed(value, digits));
export const short = (value, digits) => (missing(value) ? DASH : trimmed(value, digits));
export const degrees = (value, digits = 1) => (missing(value) ? DASH : `${signed(value, digits)}°`);

/** An amount in the main unit, such as £1.20. */
export function cash(value, digits = home.digits) {
  if (missing(value)) return DASH;
  const rounded = Number(value.toFixed(digits)) || 0;
  return home.usual ? (digits === home.digits ? home.usual : home.format(digits)).format(rounded).replace("-", "−") : signed(rounded, digits);
}
/** A price in small units, such as 27.4p. Money without small units is written in full. */
export function priceText(value) {
  if (missing(value)) return DASH;
  return home.minor ? `${trimmed(value)}${home.minor}` : cash(value, Math.max(1, home.digits));
}
export const money = (value) => (!missing(value) && home.minor && Math.abs(value) < 0.995 ? `${signed(value * 100, 0)}${home.minor}` : cash(value));

/** What a unit such as "p/kWh" or "EUR/MWh" says about its number, or null when it isn't money. */
function moneyUnit(unit) {
  const [head, per] = String(unit ?? "").split("/").map((part) => part.trim());
  const small = /^(p|pence|c|ct|cents?|¢|øre|öre|gr|rp\.?)$/i.test(head);
  if (!small && !/^([A-Z]{3}|\p{Sc}|kr\.?)$/u.test(head) && (!head || head !== home.symbol)) return null;
  return { small, times: { MWh: 0.001, Wh: 1000 }[per] ?? 1 };
}
export function inMain(value, unit) {
  const found = moneyUnit(unit);
  return found && value * found.times * (found.small ? 0.01 : 1);
}
function inSmall(value, unit) {
  const found = moneyUnit(unit);
  return found && value * found.times * (home.minor ? (found.small ? 1 : 100) : found.small ? 0.01 : 1);
}

export const percent = (value) => (missing(value) ? DASH : `${Math.round(value)}%`);
export const volume = (value, unit = "m³", digits = ["L", "gal"].includes(unit) ? 0 : 2) => (missing(value) ? DASH : `${signed(value, digits)} ${unit}`);
export function watts(value, unit = "W") {
  if (missing(value)) return DASH;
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

/* ---------- Time, always in Home Assistant's own time zone, or the screen's when that isn't known ---------- */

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

/** A date or time in the reader's own language. */
function inWords(time, zone, options) {
  const { year, month, day, hour, minute } = zoned(time, zone);
  return new Intl.DateTimeFormat(home.tag, { numberingSystem: "latn", ...options, timeZone: "UTC" }).format(Date.UTC(year, month - 1, day, hour, minute));
}
const shortDay = (weekday) => (home.british ? WEEKDAYS[weekday] : inWords(Date.UTC(2023, 0, 1 + weekday), "UTC", { weekday: "short" }));

export function clock(time, zone) {
  if (home.twelve) return inWords(time, zone, { hour: "numeric", minute: "2-digit", hour12: true });
  const { hour, minute } = zoned(time, zone);
  return `${String(hour).padStart(2, "0")}:${String(minute).padStart(2, "0")}`;
}

export function longDate(time, zone) {
  if (!home.british) return inWords(time, zone, { weekday: "long", day: "numeric", month: "long" });
  const { weekday, day, month } = zoned(time, zone);
  return `${LONG_DAYS[weekday]} ${day} ${MONTHS[month - 1]}`;
}

/** A time today, a weekday within a week, then a date. */
export function when(time, now, zone) {
  if (time === null || time === undefined) return "";
  if (time >= startOfDay(now, zone)) return clock(time, zone);
  const { weekday, day, month } = zoned(time, zone);
  if (time >= startOfDay(now, zone, -6)) return shortDay(weekday);
  return !home.british ? inWords(time, zone, { day: "numeric", month: "short" }) : `${day} ${MONTHS[month - 1].slice(0, 3)}`;
}

/** "Today", "Yesterday", then a short date. */
export function dayName(time, now, zone) {
  if (time >= startOfDay(now, zone)) return "Today";
  if (time >= startOfDay(now, zone, -1)) return "Yesterday";
  if (!home.british) return inWords(time, zone, { weekday: "short", day: "numeric", month: "short" });
  const { weekday, day, month } = zoned(time, zone);
  return `${WEEKDAYS[weekday]} ${day} ${MONTHS[month - 1].slice(0, 3)}`;
}
export const weekdayName = (time, zone) => shortDay(zoned(time, zone).weekday);

/** Labels at midnight, 06:00, noon and 18:00 along a chart. */
export function hourMarks(start, end, zone) {
  const { year, month, day } = zoned(start, zone);
  const marks = [];
  for (let days = 0; days < 3; days += 1) {
    for (const hour of [0, 6, 12, 18]) {
      const time = moment(year, month, day + days, hour, zone);
      const label = { 0: "Midnight", 12: "Noon" }[hour] ?? clock(time, zone);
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
  if (num(wind) !== null && home.uk && TO_MPH[unit]) parts.push(`wind ${Math.round(num(wind) * TO_MPH[unit])} mph`);
  else if (num(wind) !== null && text(unit)) parts.push(`wind ${Math.round(num(wind))} ${unit}`);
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

/** The price now in small units, from the sensor or else the price list. */
export function rateNow(state, slots = [], now = 0) {
  const value = reading(state);
  const price = value === null ? null : inSmall(value, state.attributes.unit_of_measurement);
  return price ?? slots.find((s) => s.start <= now && s.end > now)?.price ?? null;
}

/** Whether a price is below or above what the home chose: "cheap", "red" or nothing. The limits are in the units that are shown. */
export function rateTone(price, limits) {
  if (missing(price) || !limits) return "";
  const shown = Number(price.toFixed(3));
  return !missing(limits.low) && shown < limits.low ? "cheap" : !missing(limits.high) && shown > limits.high ? "red" : "";
}
export const hasLimits = (limits) => !missing(limits?.low) || !missing(limits?.high);

/** A number whose unit isn't money is shown as it is, without guessing. */
const asGiven = (state) => (reading(state) === null ? null : [short(reading(state), 2), text(state.attributes.unit_of_measurement)].filter(Boolean).join(" "));

export function rateText(state, slots, now) {
  const price = rateNow(state, slots, now);
  return price === null ? asGiven(state) : priceText(price);
}

export function costView(state) {
  const value = reading(state) === null ? null : inMain(reading(state), state.attributes.unit_of_measurement);
  return { value, brief: value === null ? asGiven(state) ?? DASH : money(value), full: value === null ? asGiven(state) ?? DASH : cash(value) };
}

/** Whether heat is really being asked for. A high target alone doesn’t count. */
export function heatingNow(climate, ...others) {
  if (offline(climate) || climate.state === "off") return false;
  const action = text(climate.attributes.hvac_action);
  if (action) return ["heating", "preheating"].includes(action);
  const asked = others.map((state) => (offline(state) ? null : num(state.attributes.current_heating_demand_percent))).find((value) => value !== null);
  return asked !== undefined && asked > 0;
}

/** How much electricity is being used, against the limits chosen on the Edit page. Null when it isn’t known. */
export function usageLevel(state, limits) {
  const value = reading(state);
  if (value === null || !limits) return null;
  const power = state.attributes.unit_of_measurement === "kW" ? value * 1000 : value;
  return power > limits.very_high ? "red" : power > limits.high ? "hot" : "";
}

export const USAGE_WAIT = 30_000;

/** Change colour only once the use has been elsewhere for a while, so a short burst doesn’t make it flicker. */
export function steady(old, level, now) {
  if (!old || old.level === null || level === null || old.level === level) return { level, since: null };
  const since = old.since ?? now;
  return now - since >= USAGE_WAIT ? { level, since: null } : { level: old.level, since };
}

/** What a tap on a status block switches. Null when it can't be switched now. */
export function tapView(hass, entity, name) {
  const state = stateOf(hass, entity);
  return offline(state) ? null : { entity, domain: domainOf(entity), kind: "toggle", name, on: isOn(state) };
}

export function statusItems(hass, slots, prices, now, usage = "", limits = null) {
  const at = (key) => stateOf(hass, slots[key]);
  const items = [];
  const add = (key, label, value, tone = "", tap = null) => { if (slots[key]) items.push({ key, label, value, tone, tap }); };
  add("mode", "Mode", offline(at("mode")) ? "Offline" : at("mode").state);
  const rate = rateText(at("rate"), prices, now);
  if (slots.rate || prices.length) items.push({ key: "rate", label: "Electricity rate", value: rate ?? "Offline", tone: rateTone(rateNow(at("rate"), prices, now), limits) });
  const demand = reading(at("demand"));
  add("demand", "Using now", demand === null ? "Offline" : watts(demand, at("demand").attributes.unit_of_measurement), demand === null ? "" : usage ?? "");
  const warm = heatingNow(at("climate"), at("heating_status"), at("forecast"));
  add("climate", warm ? "Heating now" : "Heating", heatingText(at("heating_status"), at("climate")), warm ? "warm" : "");
  add("parcel", "Parcel box", offline(at("parcel")) ? "Offline" : sentence(at("parcel").state), at("parcel_alert")?.state === "on" && !offline(at("parcel")) ? "hot" : "", slots.parcel_tap);
  add("bin", "Next bin", binText(at("bin"), at("bin_when")), at("bin_alert")?.state === "on" && !offline(at("bin")) ? "hot" : "");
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
  const shown = ["W", "kW"].includes(unit) ? watts(value, unit) : unit === "%" ? percent(value) : ["°C", "°F"].includes(unit) ? degrees(value) : `${trimmed(value)}${unit ? ` ${unit}` : ""}`;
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

/** Speed in the units of the road signs here. */
function speedOf(hass, attributes, fromLife360) {
  const speed = num(attributes.speed);
  if (speed === null || speed < 0) return null;
  // Life360 reports km/h when Home Assistant uses kilometres, and mph otherwise.
  const length = hass.config?.unit_system?.length;
  const unit = attributes.speed_unit ?? (fromLife360 ? { km: "km/h", mi: "mph" }[length] : null);
  return TO_MPH[unit] ? Math.round((speed * TO_MPH[unit]) / (home.miles ? 1 : TO_MPH["km/h"])) : null;
}

/** How far from home, in whole miles or kilometres. */
function distance(hass, { latitude, longitude }) {
  const house = hass.states["zone.home"]?.attributes ?? hass.config;
  const [lat, long, toLat, toLong] = [latitude, longitude, house?.latitude, house?.longitude].map((each) => (Number.isFinite(each) ? (each * Math.PI) / 180 : null));
  if ([lat, long, toLat, toLong].includes(null)) return null;
  const part = Math.sin((toLat - lat) / 2) ** 2 + Math.cos(lat) * Math.cos(toLat) * Math.sin((toLong - long) / 2) ** 2;
  return Math.max(1, Math.round(2 * 6371 * Math.asin(Math.min(1, Math.sqrt(part))) * (home.miles ? 0.621371 : 1)));
}

/** The street from an address, without the number or the country: "12-14 High Street, England". */
const streetOf = (address) => text((text(address) ?? "").split(",")[0].replace(/^\d+\w?(\s*-\s*\d+\w?)?\s+/, "")) ?? null;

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
    id: person.id, name, initial: (Array.from(name)[0] ?? "?").toLocaleUpperCase(home.tag), entity: person.entity, tracker: trackerId,
    pictures: [own?.attributes?.entity_picture, tracker?.attributes?.entity_picture].map((url) => safePicture(url, hass)).filter(Boolean),
    kind: "missing", place: null, since: null, seen: trackerSeen ?? personSeen, speed: null, battery: null, charging: false, away: null, street: null,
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
  const speed = trackerSeen === null ? null : speedOf(hass, attributes, fromLife360);
  result.away = distance(hass, attributes);
  // Life360 goes on saying "driving" for a while after someone has parked.
  if (driving && !(speed === 0 && result.place)) return { ...result, kind: "driving", place: null, speed };
  if (!result.place) return { ...result, kind: "away", street: streetOf(attributes.address) };
  // A restart makes the last change look recent, so take the earlier of the two.
  const times = [zone ? recent(state.last_changed, now) : null, recent(attributes.at_loc_since, now)].filter((time) => time !== null && time <= result.seen + 30_000);
  result.since = times.length ? Math.min(...times) : null;
  return { ...result, kind: "place" };
}

/** What the place called home is named on this page. */
const homeName = (places) => places.find((place) => place.zone === "zone.home")?.name ?? "Home";
export const atHome = (person, places) => person.kind === "place" && person.place.toLowerCase() === homeName(places).toLowerCase();

/** How many are home, in a few words. "Nobody" is only said when it's known where everyone is. */
export function homeCount(people, places) {
  const count = people.filter((person) => atHome(person, places)).length;
  if (count === people.length && count > 1) return "Everyone’s home";
  return !count && people.every((person) => ["place", "away", "driving"].includes(person.kind)) ? "Nobody’s home" : `${count} of ${people.length} home`;
}

/** What a person's tile says under their name: the first line, then the second. */
export function personTile(person, now, zone) {
  const far = person.away === null ? "" : `${person.away} ${home.miles ? "mi" : "km"} away`;
  if (person.kind === "driving") return [person.speed === 0 ? "Stopped" : person.speed === null ? "Driving" : personNote(person, now, zone), far];
  if (person.kind === "away") return [person.street ?? "Out", far];
  if (person.kind === "missing") return ["No location", ""];
  if (person.kind === "place") return [person.place, personNote(person, now, zone)];
  const hours = Math.floor((now - person.seen) / (60 * MINUTE));
  return [person.place ?? "Last seen", hours < 24 ? `${hours} h ago` : `Seen ${when(person.seen, now, zone)}`];
}

export const lowBattery = (person) => person.battery !== null && person.battery <= 20 && !person.charging;

export function personNote(person, now, zone) {
  if (person.kind === "driving") return person.speed === null ? "No speed" : `${person.speed} ${home.miles ? "mph" : "km/h"}`;
  if (person.kind === "stale") return when(person.seen, now, zone);
  return person.kind === "place" ? when(person.since, now, zone) : "";
}

/** Where someone is and since when, in a few words. */
export function personLine(person, now, zone) {
  const note = personNote(person, now, zone);
  const where = {
    driving: () => (person.speed === null ? "driving" : `driving, ${note}`), place: () => (note ? `${person.place} since ${note}` : person.place), away: () => "out",
    stale: () => `last seen${person.place ? ` at ${person.place}` : ""}${note ? `, ${note}` : ""}`, missing: () => "no location",
  }[person.kind]();
  return `${where}${person.battery === null ? "" : `, phone ${person.battery}%`}`;
}

/* ---------- The family clock ---------- */

const CLOCK_PLACES = 4; // As many as fit beside Home, Driving, Out and No location.
const FAR = 32.5; // How far out the faces sit, as a percentage of the clock's width.
const NEAR = 18.5;
const round = (value) => Math.round(value * 10) / 10;

/** The places around the clock. They stay put once seen, so the clock doesn’t rearrange itself as people come and go. */
function clockPlaces(people, places, seen) {
  const house = homeName(places);
  const same = (a, b) => a.toLowerCase() === b.toLowerCase();
  const count = (name) => people.filter((person) => person.kind === "place" && same(person.place, name)).length;
  let names = [];
  for (const name of [...places.map((place) => place.name), ...seen, ...people.filter((person) => person.kind === "place").map((person) => person.place)]) {
    if (!same(name, house) && !names.some((each) => same(each, name))) names.push(name);
  }
  if (names.length > CLOCK_PLACES) {
    const kept = [...names].sort((a, b) => count(b) - count(a)).slice(0, CLOCK_PLACES);
    names = names.filter((name) => kept.includes(name));
  }
  const spots = [{ key: "home", name: house, share: 2 }, ...names.map((name) => ({ key: `place:${name.toLowerCase()}`, name, share: 1 })),
    { key: "driving", name: "Driving", share: 1 }, { key: "out", name: "Out", share: 1 }, { key: "lost", name: "No location", share: 1 }];
  const keyOf = (person) => {
    if (person.kind === "driving") return "driving";
    if (person.kind === "stale" || person.kind === "missing") return "lost";
    if (atHome(person, places)) return "home";
    const key = person.kind === "place" ? `place:${person.place.toLowerCase()}` : "out";
    return spots.some((spot) => spot.key === key) ? key : "out";
  };
  return { spots, names, keyOf };
}

/** Everyone’s hand on the clock. Hands turn the short way round, with a whole extra turn for coming home. */
export function familyClock(old, people, places) {
  const { spots, names, keyOf } = clockPlaces(people, places, old?.names ?? []);
  const share = 360 / spots.reduce((sum, spot) => sum + spot.share, 0);
  const hands = {};
  let at = -share; // Home is in the middle at the top.
  for (const spot of spots) {
    Object.assign(spot, { middle: round(at + (spot.share * share) / 2), width: round(spot.share * share) });
    at += spot.share * share;
    const here = people.filter((person) => keyOf(person) === spot.key);
    spot.count = here.length;
    const far = here.length <= spot.share + 1 ? here.length : Math.ceil(here.length * 0.6);
    const rows = [[FAR, here.slice(0, far)], [NEAR, here.slice(far)]].filter(([, row]) => row.length);
    const room = rows.map(([reach, row]) => 2 * reach * Math.sin((spot.width / row.length / 2) * (Math.PI / 180)) * 0.94);
    const face = round(Math.min(rows.length > 1 ? 13.2 : 15, ...room));
    for (const [reach, row] of rows) row.forEach((person, i) => {
      const want = spot.middle + (i - (row.length - 1) / 2) * (spot.width / row.length);
      const before = old?.hands[person.id];
      let angle = want;
      if (before) {
        const turn = ((((want - before.angle) % 360) + 540) % 360) - 180;
        angle = before.angle + turn + (spot.key === "home" && before.spot !== "home" ? 360 : 0);
      }
      hands[person.id] = { spot: spot.key, angle: round(angle), reach, face };
    });
  }
  return { spots, names, hands };
}

/* ---------- Electricity prices ---------- */

/** Every price in today's and tomorrow's lists together, in small units and in the main one. */
export function allPrices(states) {
  const found = new Map();
  for (const state of states) {
    if (offline(state) || !Array.isArray(state.attributes.rates)) continue;
    const unit = state.attributes.unit_of_measurement;
    const scale = home.minor ? 100 : 1;
    for (const rate of state.attributes.rates) {
      const [start, end, value] = [timeOf(rate?.start), timeOf(rate?.end), num(rate?.value_inc_vat)];
      if (start === null || end === null || value === null || end <= start) continue;
      const main = inMain(value, unit) ?? value;
      found.set(start, { start, end, price: Math.round(main * 1e4) / (1e4 / scale), main });
    }
  }
  return [...found.values()].sort((a, b) => a.start - b.start);
}

/** The next 24 hours of prices. */
export const priceSlots = (states, now) => allPrices(states).filter((slot) => slot.end > now && slot.start < now + DAY);

/** Bars as percentages of the chart, with room below zero only when it is needed. */
export function priceBars(slots, now, limits = null) {
  if (!slots.length) return null;
  const start = Math.min(slots[0].start, now);
  const end = start + DAY;
  const high = Math.max(home.minor ? 5 : 0.05, ...slots.map((slot) => slot.price)) * 1.04;
  // 20p is dear in Britain. Elsewhere, dear means well above the day's average.
  const dear = home.currency === "GBP" ? 20 : (slots.reduce((sum, slot) => sum + slot.price, 0) / slots.length) * 1.25;
  const low = Math.min(0, ...slots.map((slot) => slot.price));
  const y = (price) => ((high - price) / (high - low)) * 100;
  const tone = ({ price }) => (hasLimits(limits) ? { cheap: "free", red: "high" }[rateTone(price, limits)] ?? "mid" : price <= 0 ? "free" : price > dear ? "high" : "mid");
  return {
    start, end, until: Math.min(end, slots.at(-1).end),
    bars: slots.filter((slot) => slot.start < end).map((slot) => ({
      left: ((slot.start - start) / DAY) * 100, width: ((Math.min(slot.end, end) - slot.start) / DAY) * 100,
      top: Math.min(y(slot.price), y(0)), height: Math.abs(y(slot.price) - y(0)),
      tone: tone(slot),
    })),
  };
}

/* ---------- Heating forecast ---------- */

/** When heat is expected: each run of points that ask for it. Null when the forecast doesn’t say. */
function heatSpans(points) {
  if (points.every((point) => point.heat === null)) return null;
  const spans = [];
  let open = null;
  for (const { time, heat } of points) {
    if (heat > 0) { if (!open) spans.push(open = { start: time, end: time }); } else if (open) { open.end = time; open = null; }
  }
  if (open) open.end = points.at(-1).time;
  return spans.filter((span) => span.end > span.start);
}

/** The next change in the heating, in words. */
export function heatWords(data, now, zone) {
  if (!data?.heat) return "";
  const about = (time) => clock(Math.round(time / (5 * MINUTE)) * 5 * MINUTE, zone);
  const next = data.heat.find((span) => span.end > now);
  if (!next) return "No heating expected";
  if (next.start > now) return `Heating from ${about(next.start)}`;
  return next.end >= data.end ? "Heating now" : `Heating until ${about(next.end)}`;
}

export function forecast(state, now, zone) {
  const list = offline(state) || !Array.isArray(state.attributes.forecast) ? [] : state.attributes.forecast;
  const points = list.map((row) => ({ time: timeOf(row?.datetime), inside: num(row?.temperature), outside: num(row?.outdoor_temperature), target: num(row?.target_temperature), heat: num(row?.heating_demand_percent) }))
    .filter((point) => point.time !== null && point.inside !== null && point.time >= now - 15 * MINUTE && point.time <= now + DAY)
    .sort((a, b) => a.time - b.time);
  if (points.length < 2) return null;
  const night = points.filter(({ time }) => { const { hour } = zoned(time, zone); return hour >= 22 || hour < 7; });
  const every = Math.max(1, Math.ceil(points.length / 72));
  const kept = points.filter((_, i) => i % every === 0 || i === points.length - 1);
  const values = kept.flatMap(({ inside, outside, target }) => [inside, outside, target]).filter((value) => value !== null);
  return {
    points: kept, heat: heatSpans(points), start: kept[0].time, end: kept.at(-1).time, overnight: night.length ? Math.min(...night.map((point) => point.inside)) : null,
    low: Math.min(...values) - 1, high: Math.max(...values) + 1.5,
  };
}

/* ---------- Water ---------- */

export const weekStart = (now, zone) => startOfDay(now, zone, -((zoned(now, zone).weekday - home.firstDay + 7) % 7));

export const historyPoints = (rows) => (rows ?? [])
  .map((row) => ({ value: num(row.s ?? row.state), time: num(row.lu) !== null ? row.lu * 1000 : num(row.lc) !== null ? row.lc * 1000 : timeOf(row.last_updated ?? row.last_changed) }))
  .filter((point) => point.value !== null && point.time !== null)
  .sort((a, b) => a.time - b.time);

/** Water used each day this week. A day without history is null, never zero. */
export function waterWeek(points, current, now, zone) {
  const begin = weekStart(now, zone);
  const today = startOfDay(now, zone);
  const days = Array.from({ length: 7 }, (_, i) => {
    const start = startOfDay(begin, zone, i);
    return { label: shortDay((home.firstDay + i) % 7), start, end: startOfDay(begin, zone, i + 1), today: start === today, future: start > now, value: null };
  });
  if (!meterDays(days, points, current, now)) return { days, today: null, week: null };
  const past = days.filter((day) => !day.future);
  return {
    days, today: past.at(-1).value,
    week: past.some((day) => day.value === null) ? null : past.reduce((sum, day) => sum + day.value, 0),
  };
}

/** What a water meter counted on each of these days. Returns whether there was anything to go by. */
export function meterDays(days, points, current, now) {
  let all = points ? [...points] : [];
  if (points && current !== null) all.push({ value: current, time: now });
  if (all.length < 2) return false;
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
  return true;
}

const METER_LATE = 30 * MINUTE;
export function waterStatus(hass, slots, now, zone) {
  const [meter, problem, flowState, stamp] = ["water_meter", "water_problem", "water_flow", "water_time"].map((key) => stateOf(hass, slots[key]));
  const flow = reading(flowState);
  const read = slots.water_time ? (offline(stamp) ? null : recent(stamp.state, now)) : recent(meter?.last_reported ?? meter?.last_updated, now);
  const base = { flow, flowUnit: flowState?.attributes?.unit_of_measurement ?? "m³/h", value: reading(meter), unit: meter?.attributes?.unit_of_measurement ?? "m³", read };
  if (slots.water_meter && base.value === null) return { ...base, flow: null, short: "Meter offline", long: "The meter is offline", warn: true };
  if (problem?.state === "on") return { ...base, short: "Check the meter", long: "The meter reports a problem", warn: true };
  if (!slots.water_meter) return { ...base, short: flow === null ? "" : flow > 0 ? "Running" : "Not running", long: "", warn: false };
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
  const reach = reading(range);
  const unit = range?.attributes?.unit_of_measurement === "km" ? "km" : "mi";
  const wanted = home.miles ? "mi" : "km";
  return {
    name: car.name, battery: reading(battery), offline: Boolean(car.battery) && reading(battery) === null,
    range: reach === null ? null : `${Math.round(unit === wanted ? reach : unit === "km" ? reach / 1.609344 : reach * 1.609344)} ${wanted}`,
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

/* ---------- What there is to show ---------- */

const NEEDS = {
  status: ["mode", "rate", "demand", "climate", "parcel", "bin", "rates_today", "rates_tomorrow"], forecast: ["forecast"],
  energy: ["rate", "rates_today", "rates_tomorrow", "cost_electricity", "cost_gas"], water: ["water_meter", "water_flow", "water_camera"],
};
export const hasAny = (layout, ...keys) => keys.some((key) => layout.slots[key]);
const hasRooms = (layout) => layout.rooms.some((room) => room.temperature || room.humidity || room.light_level || room.controls.length);

/** Whether anything has been chosen for a section of the Home page. */
export function hasSection(layout, key) {
  if (key === "household") return layout.people.length > 0;
  if (key === "cars") return layout.cars.length > 0;
  return key === "rooms" ? hasRooms(layout) : hasAny(layout, ...NEEDS[key]);
}
export const shownSections = (layout) => layout.sections.filter((section) => section.visible && hasSection(layout, section.key));

/** The pages with nothing to show, as a set of tab keys. */
export function emptyTabs(layout) {
  const full = {
    home: shownSections(layout).length > 0, rooms: hasRooms(layout),
    energy: hasAny(layout, "demand", "use_electricity", "use_gas", "water_meter", ...NEEDS.energy) || Boolean(layout.devices?.length), map: layout.people.length > 0,
  };
  return new Set(Object.keys(full).filter((key) => !full[key]));
}

/** Every entity whose state changes what is drawn. */
export function watched(hass, layout) {
  const ids = new Set(["sun.sun"]);
  const add = (...list) => list.forEach((id) => { if (id) ids.add(id); });
  add(...Object.values(layout.slots), ...layout.places.map((place) => place.zone));
  for (const person of layout.people) add(person.entity, person.tracker, trackerFor(hass, person), hass.states[person.entity]?.attributes?.source);
  for (const car of layout.cars) add(car.battery, car.range);
  for (const device of layout.devices ?? []) add(device.power);
  for (const room of layout.rooms) {
    add(room.temperature, room.humidity, room.light_level);
    for (const control of room.controls) add(control.entity, ...control.details.map((detail) => detail.entity));
  }
  return ids;
}
