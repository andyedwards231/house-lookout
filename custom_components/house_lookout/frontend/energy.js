// House Lookout: what each day's electricity, gas and water came to, and what is using power now.
import { DAY, HOUR, allPrices, inMain, num, priceSlots, reading, startOfDay, stateOf } from "./logic.js";

/** How many days before today can be looked at. */
export const BACK = 13;
const METERS = ["cost_electricity", "cost_gas", "use_electricity", "use_gas", "water_meter"];
const ENERGY = { Wh: 0.001, kWh: 1, MWh: 1000, GJ: 1000 / 3.6, MJ: 1 / 3.6 };
const POWER = { mW: 0.001, W: 1, kW: 1000, MW: 1e6 };
/** Cubic metres in each unit a water meter may use. */
const CUBIC = { "m³": 1, L: 0.001, gal: 0.003785411784, "ft³": 0.028316846592, CCF: 2.8316846592 };

const unitOf = (state) => state?.attributes?.unit_of_measurement;
const sum = (list) => list.reduce((total, value) => total + value, 0);

/** The recorded sensors the Energy and water page needs. */
export function energyIds(layout) {
  const { slots, devices = [] } = layout;
  return [...new Set([...METERS.map((key) => slots[key]), slots.demand, slots.rate, ...devices.map((device) => device.power)].filter(Boolean))].sort();
}

/** Units asked of the recorder, so that every power is in kW and every energy in kWh. */
export const UNITS = { power: "kW", energy: "kWh" };

/** Watts from a power sensor, or null. */
export function powerOf(state) {
  const value = reading(state);
  return value === null ? null : value * (POWER[unitOf(state)] ?? 1);
}

/** An amount used, with energy always in kWh. */
function used(state) {
  const value = reading(state);
  const unit = unitOf(state);
  return value === null ? { value: null, unit } : unit in ENERGY ? { value: value * ENERGY[unit], unit: "kWh" } : { value, unit };
}

/** Just after midnight a daily sensor can still hold yesterday's total. That isn't today's. */
function fresh(state, now, zone) {
  const reset = Date.parse(state?.attributes?.last_reset ?? "");
  return !(reset >= startOfDay(now, zone, -1) - HOUR && reset < startOfDay(now, zone) - HOUR);
}

/** What a day costs before anything is used, when the sensor says that it counts it. */
function standingOf(state, cost) {
  const value = num(state?.attributes?.standing_charge);
  const charge = value === null ? null : inMain(value, unitOf(state));
  return charge > 0 && cost !== null && cost >= charge - 0.01 ? charge : 0;
}

/**
 * Turn the recorder's rows into days: today first, then yesterday and so on.
 * `past` is hour by hour and `today` is every five minutes. A day without a record is null, never zero.
 */
export function energyDays({ past = {}, today = {} }, hass, layout, now, zone) {
  const { slots, devices = [] } = layout;
  const starts = Array.from({ length: BACK + 2 }, (_, i) => startOfDay(now, zone, 1 - i));
  const at = (key) => stateOf(hass, slots[key]);
  /** Each day's rows for a sensor. The day it was first recorded isn't whole, so it is left out. */
  const sorted = (id) => {
    const days = Array.from({ length: BACK + 1 }, () => null);
    const rows = id ? [...(past[id] ?? []), ...(today[id] ?? [])] : [];
    for (const row of rows) {
      const day = starts.findIndex((start) => row.start >= start) - 1;
      if (day >= 0 && day <= BACK) (days[day] ??= []).push(row);
    }
    const first = days.findLastIndex(Boolean);
    if (first >= 0 && days[first][0].start > starts[first + 1] + HOUR) days[first] = null;
    return days;
  };
  const list = (rows, read) => {
    const found = rows?.map((row) => ({ start: row.start, value: read(row) })).filter((row) => row.value !== null);
    return found?.length ? found : null;
  };
  const grown = (row) => num(row.change);
  /** Average kW over a while is energy. */
  const drawn = (row) => { const mean = num(row.mean); return mean === null ? null : Math.max(0, mean) * ((row.end - row.start) / HOUR); };
  const rows = Object.fromEntries([...METERS, "rate"].map((key) => [key, sorted(slots[key])]));
  const demand = slots.use_electricity ? null : sorted(slots.demand);
  const powers = devices.map((device) => ({ id: device.id, days: sorted(device.power) }));
  const lists = allPrices([at("rates_today"), at("rates_tomorrow")]);
  const rateUnit = unitOf(at("rate"));

  return Array.from({ length: BACK + 1 }, (_, day) => {
    const total = (key) => { const found = list(rows[key][day], grown); return found && sum(found.map((row) => row.value)); };
    const cost = (key) => { const value = total(key); return value === null ? null : inMain(value, unitOf(at(key))); };
    const means = new Map((list(rows.rate[day], (row) => num(row.mean)) ?? []).map((row) => [row.start, inMain(row.value, rateUnit)]));
    const price = (time) => means.get(time) ?? lists.find((each) => each.start <= time && each.end > time)?.main ?? null;
    const electricity = demand ? list(demand[day], drawn) : list(rows.use_electricity[day], grown);
    const kwh = electricity && sum(electricity.map((row) => row.value));
    const paid = cost("cost_electricity");
    const average = kwh > 0 && paid !== null ? (paid - standingOf(at("cost_electricity"), paid)) / kwh : null;
    const priced = (electricity ?? []).map((row) => ({ kwh: row.value, price: price(row.start) })).filter((row) => row.price !== null);
    const [low, high] = [Math.min(...priced.map((row) => row.price)), Math.max(...priced.map((row) => row.price))];
    const most = sum(priced.map((row) => row.kwh * (high - low)));
    const saved = sum(priced.map((row) => row.kwh * (high - row.price)));
    return {
      start: starts[day + 1],
      cost: { electricity: paid, gas: cost("cost_gas") },
      used: { electricity: kwh, gas: total("use_gas") }, water: total("water_meter"),
      // With two prices a day, this is exactly the share bought at the lower one.
      cheap: most > 0 ? { share: saved / most, saved } : null,
      devices: powers.flatMap(({ id, days }) => {
        const found = list(days[day], drawn);
        if (!found) return [];
        const known = found.map((row) => row.value * (price(row.start) ?? average ?? NaN));
        return [{ id, kwh: sum(found.map((row) => row.value)), cost: known.some(Number.isNaN) ? null : sum(known) }];
      }),
    };
  });
}

/** Cubic metres, whatever the meter counts in, or null for a unit nobody knows. */
export const cubic = (value, unit) => (value === null || !(unit in CUBIC) ? null : value * CUBIC[unit]);

/** One day for the page. Today's totals come from the sensors themselves, so they are never behind. */
export function dayBill(day, back, water, { hass, layout, now, zone }) {
  const { slots } = layout;
  const live = (key) => { const state = stateOf(hass, slots[key]); return state && fresh(state, now, zone) ? state : undefined; };
  const sides = ["electricity", "gas"].filter((key) => slots[`cost_${key}`] || slots[`use_${key}`]).map((key) => {
    const today = used(live(`use_${key}`));
    const state = live(`cost_${key}`);
    const unit = used(stateOf(hass, slots[`use_${key}`])).unit ?? "kWh";
    return {
      key, costed: Boolean(slots[`cost_${key}`]), unit,
      cost: back ? day?.cost[key] ?? null : reading(state) === null ? null : inMain(reading(state), unitOf(state)),
      used: !back && slots[`use_${key}`] ? today.value : day?.used[key] ?? null,
    };
  });
  if (slots.water_meter) {
    const unit = unitOf(stateOf(hass, slots.water_meter)) ?? "m³";
    const amount = water ?? day?.water ?? null;
    const volume = cubic(amount, unit);
    const costed = layout.water_price !== null && layout.water_price !== undefined && unit in CUBIC;
    sides.push({ key: "water", costed, unit, cost: costed && volume !== null ? volume * layout.water_price : null, used: amount });
  }
  const costed = sides.filter((side) => side.costed);
  const known = costed.filter((side) => side.cost !== null);
  return { sides, total: known.length ? sum(known.map((side) => side.cost)) : null, missing: known.length ? costed.filter((side) => side.cost === null).map((side) => side.key) : [] };
}

const NAMED = 4;
/** Where a day's electricity money went: each device, the rest of the house and the standing charge. */
export function whereItWent(day, cost, { hass, layout }) {
  if (!(cost > 0)) return [];
  const standing = standingOf(stateOf(hass, layout.slots.cost_electricity), cost);
  const names = new Map((layout.devices ?? []).map((device) => [device.id, device.name]));
  const found = (day?.devices ?? []).filter((each) => each.cost >= 0.005 && names.has(each.id)).sort((a, b) => b.cost - a.cost).slice(0, NAMED);
  if (!found.length) return [];
  // The sensors can add up to slightly more than the meter does.
  const room = Math.max(0, cost - standing);
  const all = sum(found.map((each) => each.cost));
  const fit = all > room ? room / all : 1;
  const rest = room - all * fit;
  return [
    ...found.map((each) => ({ name: names.get(each.id), cost: each.cost * fit, kind: "device" })),
    { name: "Everything else", cost: rest, kind: "rest" }, { name: "Standing charge", cost: standing, kind: "standing" },
  ].filter((part) => part.cost >= 0.005).map((part) => ({ ...part, share: part.cost / cost }));
}

const ROWS = 7;
/** What is using power now, biggest first, with what no sensor accounts for. */
export function usingNow({ hass, layout }) {
  const total = powerOf(stateOf(hass, layout.slots.demand));
  const each = (layout.devices ?? []).map((device) => ({ name: device.name, watts: powerOf(stateOf(hass, device.power)) }));
  const silent = each.filter((device) => device.watts === null).map((device) => device.name);
  const rows = each.filter((device) => device.watts >= 1).sort((a, b) => b.watts - a.watts);
  const known = sum(rows.map((device) => device.watts));
  const others = rows.length > ROWS ? rows.splice(ROWS - 1) : [];
  const rest = total === null ? 0 : total - known;
  if (each.length && rest >= 1) rows.push({ name: "Not measured", watts: rest, rest: true });
  rows.sort((a, b) => b.watts - a.watts);
  if (others.length) rows.push({ name: `${others.length} others`, watts: sum(others.map((device) => device.watts)) });
  const most = Math.max(total ?? 0, known, 1);
  return { total: layout.slots.demand ? total : each.length > silent.length ? known : null, rows: rows.map((row) => ({ ...row, share: row.watts / most })), silent };
}

/** The coming day's prices joined into runs, and when the next better price begins. */
export function tariff(states, now) {
  const all = allPrices(states);
  const slots = priceSlots(states, now);
  const different = new Set(all.map((slot) => slot.price));
  const runs = [];
  for (const slot of slots) {
    const last = runs.at(-1);
    if (last && last.price === slot.price && last.end === slot.start) last.end = slot.end;
    else runs.push({ ...slot, start: runs.length ? slot.start : Math.max(slot.start, now) });
  }
  for (const run of runs) run.end = Math.min(run.end, now + DAY);
  const low = Math.min(...different);
  const current = runs[0]?.start <= now ? runs[0] : null;
  const simple = different.size <= 2;
  const cheapest = runs.length ? runs.reduce((best, run) => (run.price < best.price ? run : best)) : null;
  return {
    slots, runs, simple, low, current, varies: different.size > 1,
    cheap: Boolean(current) && different.size > 1 && current.price === (simple ? low : cheapest.price),
    // With two prices, the next change is what matters. With many, it is the cheapest time to come.
    next: simple ? runs[current ? 1 : 0] ?? null : cheapest === current ? null : cheapest,
  };
}

/** "12 h 48 min". */
export function wait(time) {
  const minutes = Math.max(1, Math.round(time / 60_000));
  const hours = Math.floor(minutes / 60);
  return [hours ? `${hours} h` : "", minutes % 60 ? `${minutes % 60} min` : ""].filter(Boolean).join(" ");
}
