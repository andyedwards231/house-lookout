// What each day came to, what is using power now and when the price changes.
import assert from "node:assert/strict";
import test from "node:test";
import { dayBill, energyDays, energyIds, tariff, usingNow, wait, whereItWent } from "../custom_components/house_lookout/frontend/energy.js";
import { amount, choose, copy, dropProblem, problemTitle, unnamed } from "../custom_components/house_lookout/frontend/edit.js";
import { tabletMove } from "../custom_components/house_lookout/frontend/alarm.js";
import { useHome } from "../custom_components/house_lookout/frontend/logic.js";
import { pageView } from "../custom_components/house_lookout/frontend/views.js";
import { FakeHome, ZONE } from "../preview/fake.js";

const HOUR = 3_600_000;
const NOW = Date.parse("2027-01-02T12:00:00Z");
const TODAY = Date.parse("2027-01-02T00:00:00Z");
const DAY = 24 * HOUR;
useHome(new FakeHome({ now: NOW }).hass, null);
const near = (a, b, words) => assert.ok(Math.abs(a - b) < 1e-6, `${words ?? ""} ${a} is not ${b}`);
const state = (value, unit, attributes = {}) => ({ state: String(value), attributes: { unit_of_measurement: unit, ...attributes } });
const layout = (changes = {}) => ({ slots: { cost_electricity: "sensor.cost", use_electricity: "sensor.used", rate: "sensor.rate", ...changes.slots }, devices: [{ id: "car", name: "Car", power: "sensor.car" }], water_price: null, ...changes, ...(changes.slots ? { slots: { cost_electricity: "sensor.cost", use_electricity: "sensor.used", rate: "sensor.rate", ...changes.slots } } : {}) });
const states = (extra = {}) => ({ states: { "sensor.cost": state(5, "GBP"), "sensor.used": state(20, "kWh"), "sensor.rate": state(30, "p/kWh"), "sensor.car": state(7, "kW"), ...extra } });
const hours = (from, count, make) => Array.from({ length: count }, (_, i) => ({ start: from + i * HOUR, end: from + (i + 1) * HOUR, ...make(i) }));
const context = (home, extra = {}) => ({ hass: home.hass, layout: home.view().layout, now: home.now, zone: ZONE, admin: true, ui: { tab: "energy", menu: false, connected: true, badPictures: new Map(), pending: {}, water: null, days: null, back: 0, problems: 0, ...extra } });
async function opened(options, extra) {
  const home = new FakeHome({ now: NOW, ...options });
  const { layout: shown } = home.view();
  const ask = (period, start, end) => home.callWS({ type: "recorder/statistics_during_period", period, start_time: new Date(start).toISOString(), ...(end ? { end_time: new Date(end).toISOString() } : {}), statistic_ids: energyIds(shown) });
  const days = energyDays({ past: await ask("hour", TODAY - 13 * DAY, TODAY), today: await ask("5minute", TODAY) }, home.hass, shown, NOW, ZONE);
  return { home, days, words: (more) => pageView(context(home, { days, ...extra, ...more })).replace(/<[^>]*>/g, " ").replace(/\s+/g, " ") };
}

test("a day's cost, use and devices come from the recorder's hours", () => {
  const start = TODAY - DAY;
  const past = {
    "sensor.cost": hours(start, 24, (i) => ({ change: i < 6 ? 0.7 : 0.3 })), "sensor.used": hours(start, 24, (i) => ({ change: i < 6 ? 7 : 1 })),
    "sensor.rate": hours(start, 24, (i) => ({ mean: i < 6 ? 10 : 30 })), "sensor.car": hours(start, 24, (i) => ({ mean: i < 6 ? 6 : 0, change: null })),
  };
  const day = energyDays({ past }, states(), layout(), NOW, ZONE)[1];
  near(day.cost.electricity, 9.6);
  near(day.used.electricity, 60);
  near(day.devices[0].kwh, 36);
  near(day.devices[0].cost, 3.6);
  near(day.cheap.share, 42 / 60);
  near(day.cheap.saved, 8.4);
});

test("a day without a record is not a free day, and neither is the day recording began", () => {
  const days = energyDays({ past: { "sensor.cost": hours(TODAY - DAY - 8 * HOUR, 32, () => ({ change: 0.1 })) } }, states(), layout(), NOW, ZONE);
  near(days[1].cost.electricity, 2.4);
  assert.equal(days[2].cost.electricity, null);
  assert.equal(days[3].cost.electricity, null);
  assert.equal(energyDays({}, states(), layout(), NOW, ZONE)[0].cost.electricity, null);
  const bill = dayBill(days[3], 3, null, { hass: states(), layout: layout(), now: NOW, zone: ZONE });
  assert.deepEqual([bill.total, bill.missing], [null, []]);
});

test("the days when the clocks change keep all their hours", () => {
  const now = Date.parse("2026-10-27T12:00:00Z");
  const start = Date.parse("2026-10-24T23:00:00Z"); // Sunday 25 October, 25 hours long in London.
  const days = energyDays({ past: { "sensor.cost": hours(start - DAY, 24 * 4, () => ({ change: 1 })) } }, states(), layout(), now, "Europe/London");
  near(days[2].cost.electricity, 25);
  near(days[1].cost.electricity, 24);
});

test("without a price for the hour, a device pays the day's average", () => {
  const start = TODAY - DAY;
  const past = { "sensor.cost": hours(start, 24, () => ({ change: 0.25 })), "sensor.used": hours(start, 24, () => ({ change: 1 })), "sensor.car": hours(start, 24, () => ({ mean: 0.5 })) };
  near(energyDays({ past }, states(), layout(), NOW, ZONE)[1].devices[0].cost, 3);
  const nothing = energyDays({ past: { "sensor.car": past["sensor.car"] } }, states(), layout(), NOW, ZONE)[1];
  assert.equal(nothing.devices[0].cost, null);
  // With no meter for the use, the power being used stands in for it.
  const demand = energyDays({ past: { "sensor.demand": hours(start, 24, () => ({ mean: 0.5 })) } }, states(), layout({ slots: { use_electricity: null, demand: "sensor.demand" } }), NOW, ZONE)[1];
  near(demand.used.electricity, 12);
});

test("just after midnight, yesterday's total isn't shown as today's", () => {
  const now = TODAY + 5 * 60_000;
  const at = (reset) => dayBill(undefined, 0, null, { hass: states({ "sensor.cost": state(9, "GBP", { last_reset: reset }) }), layout: layout(), now, zone: ZONE }).total;
  assert.equal(at("2027-01-01T00:00:00+00:00"), null);
  assert.equal(at("2027-01-02T00:00:00+00:00"), 9);
  assert.equal(at(undefined), 9);
  assert.equal(at("1970-01-01T00:00:00+00:00"), 9);
});

test("water has a cost only with a price, in whatever unit it is measured", () => {
  const bill = (unit, water_price, used) => dayBill(undefined, 1, used, { hass: states({ "sensor.water": state(100, unit) }), layout: layout({ slots: { cost_electricity: null, use_electricity: null, water_meter: "sensor.water" }, water_price }), now: NOW, zone: ZONE }).sides[0];
  near(bill("m³", 4, 0.3).cost, 1.2);
  near(bill("L", 4, 300).cost, 1.2);
  assert.deepEqual([bill("m³", null, 0.3).cost, bill("m³", null, 0.3).costed, bill("m³", null, 0.3).used], [null, false, 0.3]);
  assert.equal(bill("buckets", 4, 3).costed, false);
});

test("the parts of the bill always add up to it", () => {
  const hass = states({ "sensor.cost": state(5, "GBP", { standing_charge: 0.6 }) });
  const parts = (cost, devices) => whereItWent({ devices }, cost, { hass, layout: { ...layout(), devices: [1, 2, 3, 4, 5].map((id) => ({ id, name: `Device ${id}`, power: `sensor.${id}` })) } });
  const many = parts(5, [1, 2, 3, 4, 5].map((id) => ({ id, cost: id / 10 })));
  assert.deepEqual(many.map((part) => part.name), ["Device 5", "Device 4", "Device 3", "Device 2", "Everything else", "Standing charge"]);
  for (const found of [many, parts(5, [{ id: 1, cost: 9 }])]) near(found.reduce((sum, part) => sum + part.cost, 0), 5);
  assert.deepEqual([parts(0, [{ id: 1, cost: 1 }]), parts(5, []), parts(null, [{ id: 1, cost: 1 }])], [[], [], []]);
});

test("what is using power is in order, with the rest and the silent ones named", () => {
  const devices = Array.from({ length: 9 }, (_, i) => ({ id: `d${i}`, name: `Device ${i}`, power: `sensor.d${i}` }));
  const all = Object.fromEntries(devices.map((device, i) => [device.power, state(i === 0 ? "unavailable" : i === 1 ? 2 : i * 10, i === 1 ? "kW" : "W")]));
  const found = usingNow({ hass: { states: { ...all, "sensor.demand": state(3, "kW") } }, layout: { slots: { demand: "sensor.demand" }, devices } });
  assert.equal(found.total, 3000);
  assert.deepEqual(found.rows.map((row) => row.name), ["Device 1", "Not measured", "Device 8", "Device 7", "Device 6", "Device 5", "Device 4", "2 others"]);
  near(found.rows.reduce((sum, row) => sum + row.watts, 0), 3000);
  assert.deepEqual(found.silent, ["Device 0"]);
  // Sensors that run ahead of the meter never leave less than nothing.
  const ahead = usingNow({ hass: { states: { ...all, "sensor.demand": state(500, "W") } }, layout: { slots: { demand: "sensor.demand" }, devices } });
  assert.ok(ahead.rows.every((row) => !row.rest && row.share <= 1));
  assert.equal(usingNow({ hass: { states: {} }, layout: { slots: { demand: "sensor.demand" }, devices } }).total, null);
});

const list = (start, prices) => state("x", undefined, { rates: prices.map((price, i) => ({ start: new Date(start + i * HOUR).toISOString(), end: new Date(start + (i + 1) * HOUR).toISOString(), value_inc_vat: price })) });

test("with two prices the next change is given, and with many the cheapest to come", () => {
  const two = tariff([list(TODAY, Array.from({ length: 48 }, (_, i) => (i % 24 < 5 ? 0.1 : 0.3)))], NOW);
  assert.deepEqual([two.simple, two.cheap, two.runs.length, two.next.price, two.next.start], [true, false, 3, 10, TODAY + DAY]);
  const night = tariff([list(TODAY, Array.from({ length: 48 }, (_, i) => (i % 24 < 5 ? 0.1 : 0.3)))], TODAY + HOUR);
  assert.deepEqual([night.cheap, night.next.price, night.next.start], [true, 30, TODAY + 5 * HOUR]);
  const many = tariff([list(TODAY, Array.from({ length: 24 }, (_, i) => (i === 20 ? -0.02 : 0.2 + i / 1000)))], NOW);
  assert.deepEqual([many.simple, many.cheap, many.next.price, many.next.start], [false, false, -2, TODAY + 20 * HOUR]);
  const flat = tariff([list(TODAY, Array(24).fill(0.25))], NOW);
  assert.deepEqual([flat.cheap, flat.next, flat.varies], [false, null, false]);
  assert.deepEqual([tariff([undefined], NOW).runs, tariff([undefined], NOW).cheap, tariff([undefined], NOW).next], [[], false, null]);
  const old = tariff([list(TODAY - DAY, Array.from({ length: 24 }, (_, i) => i))], NOW);
  assert.deepEqual([old.runs, old.cheap, old.next], [[], false, null]);
  assert.deepEqual([wait(12.8 * HOUR), wait(HOUR), wait(5 * 60_000), wait(0)], ["12 h 48 min", "1 h", "5 min", "1 min"]);
});

test("the page shows the day, the week, what is on and the next price", async () => {
  const { words, home, days } = await opened({ two: true });
  const today = words();
  for (const said of ["Cost so far today", "Where the electricity went", "at the cheap price, saving £", "Car £", "Standing charge £0.60", "Last 7 days, £", "Using now", "Not measured", "10p from 23:30, in 11 h 30 min"]) assert.ok(today.includes(said), `${said} in ${today}`);
  const before = words({ back: 8 });
  assert.match(before, /Cost for the day.*Fri 25 Dec.*The week before, £/);
  assert.ok(!/undefined|NaN|null/.test(today + before));
  // Lots of power only stands out when it isn't the cheap price.
  const card = (now) => pageView({ ...context(home, { days, usage: { level: "red" } }), now });
  assert.match(card(NOW), /using heavy/);
  assert.doesNotMatch(card(TODAY + HOUR), /using heavy/);
});

test("what has no reading is said, and the rest of the page still works", async () => {
  const { home, words, days } = await opened({ two: true, recorded: 3 });
  assert.match(words({ back: 5 }), /Cost for the day.*–/);
  assert.ok(!words().includes("Last 7 days, £"), "a week with gaps has no total");
  home.states["sensor.gas_cost"] = { ...home.states["sensor.gas_cost"], state: "unavailable" };
  assert.match(words(), /Without gas, which has no reading yet/);
  const gaps = days.map((day, back) => (back === 2 ? { ...day, cost: { ...day.cost, gas: null } } : day));
  const html = pageView(context(home, { days: gaps }));
  assert.match(html, /class="partial"[^>]*aria-label="Thu 31 Dec, at least £[\d.]+"/);
  assert.equal(html.split('class="partial"').length, 3, "that day, and today while gas is unavailable");
  assert.match(pageView(context(home)), /Reading past days/);
  assert.doesNotMatch(pageView(context(home, { days: [] })), /Reading past days/);
});

test("devices and the water price are set on the Edit page", () => {
  const draft = copy(new FakeHome({ now: NOW }).layout);
  choose(draft, "devices/+", "sensor.heated_towel_rail_power", {});
  const added = draft.devices.at(-1);
  assert.deepEqual([added.name, added.power.entity_id], ["Heated towel rail", "sensor.heated_towel_rail_power"]);
  added.name = " ";
  assert.equal(unnamed(draft), "Give every device a name first.");
  const problem = { kind: "device", id: added.id, key: "power", entity_id: added.power.entity_id, reason: "removed", about: { of: "Towel rail" } };
  assert.equal(problemTitle(problem), "The power sensor for Towel rail no longer exists");
  dropProblem(draft, problem);
  assert.equal(draft.devices.length, 4);
  assert.deepEqual(["", " 3.85 ", "3,85", "0", "-1", "lots", "5000"].map(amount), [null, 3.85, 3.85, undefined, undefined, undefined, undefined]);
});

test("a tablet left on an earlier day goes back to today", () => {
  assert.deepEqual(tabletMove({ tablet: true, night: false, home: "energy", back: 1000, idle: 2000, tab: "an earlier day" }), { tab: "energy" });
});
