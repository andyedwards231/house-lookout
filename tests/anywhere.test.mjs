// The same home in other countries, and a home where little or nothing has been chosen.
import assert from "node:assert/strict";
import test from "node:test";
import * as L from "../custom_components/house_lookout/frontend/logic.js";
import { pageView } from "../custom_components/house_lookout/frontend/views.js";
import { FakeHome, ZONE } from "../preview/fake.js";

const NOW = Date.parse("2026-12-27T18:04:00Z");
const TABS = ["home", "rooms", "energy", "map"];
const spaces = (value) => value.replace(/[\u00a0\u202f]/g, " ");
const state = (value, unit, extra = {}) => ({ entity_id: "sensor.x", state: String(value), attributes: { ...(unit ? { unit_of_measurement: unit } : {}), ...extra } });
const settle = (language, country, currency, extra = {}, length = "km") => L.useHome({ states: {}, locale: { language, ...extra }, config: { country, currency, unit_system: { length } } });
const rate = (value, unit) => spaces(L.rateText(state(value, unit), [], NOW));
const page = (home, tab, admin = true) => pageView({ hass: home.hass, layout: home.view().layout, now: NOW, zone: ZONE, admin, ui: { tab, room: null, menu: false, connected: true, waiting: "", message: null, problems: 0, badPictures: new Map(), pending: {}, water: null, camera: null, map: "empty", editor: null } });
const words = (html) => spaces(html.replace(/<[^>]+>/g, " ").replace(/\s+/g, " "));
const without = (home, ...keys) => { for (const key of keys) home.layout.slots[key] = null; return home; };

/* ---------- Other countries ---------- */

test("Home Assistant's plain English is British in Britain", () => {
  for (const [language, country] of [["en-GB", null], ["en-GB", "GB"], ["en", "GB"]]) {
    settle(language, country, "GBP");
    assert.deepEqual([L.clock(NOW, ZONE), L.longDate(NOW, ZONE), L.cash(1.2), L.money(0.77), L.priceText(27.4)], ["18:04", "Sunday 27 December", "£1.20", "77p", "27.4p"]);
    assert.equal(L.when(Date.parse("2026-09-20T12:00:00Z"), NOW, ZONE), "20 Sep");
  }
});

test("the United States", () => {
  settle("en", "US", "USD", {}, "mi");
  assert.deepEqual([L.clock(NOW, "America/New_York"), L.longDate(NOW, ZONE)].map(spaces), ["1:04 PM", "Sunday, December 27"]);
  assert.equal(L.when(Date.parse("2026-12-01T12:00:00Z"), NOW, ZONE), "Dec 1");
  assert.deepEqual([L.cash(-1.2), L.money(0.77), rate(0.314, "USD/kWh"), rate(31.4, "¢/kWh")], ["−$1.20", "77¢", "31.4¢", "31.4¢"]);
  assert.deepEqual(L.waterWeek(null, 1, NOW, ZONE).days.map((day) => day.label), ["Sun", "Mon", "Tue", "Wed", "Thu", "Fri", "Sat"]);
  assert.equal(L.weatherLine({ state: "sunny", attributes: { temperature: 71, wind_speed: 9.6, wind_speed_unit: "mph" } }), "71°, sunny, wind 10 mph");
  assert.equal(L.volume(1234.4, "gal"), "1234 gal");
});

test("Germany", () => {
  settle("de", "DE", "EUR");
  assert.deepEqual([L.clock(NOW, ZONE), L.longDate(NOW, ZONE), L.degrees(14.5), L.watts(1530)], ["18:04", "Sonntag, 27. Dezember", "14,5°", "1,5 kW"]);
  assert.deepEqual([L.cash(1.2), L.money(0.77), rate(0.2834, "EUR/kWh"), rate(283.4, "€/MWh"), rate(-4.4, "ct/kWh")].map(spaces), ["1,20 €", "77 ct", "28,3 ct", "28,3 ct", "−4,4 ct"]);
  assert.equal(L.weatherLine({ state: "sunny", attributes: { temperature: -0.2, wind_speed: 34.9, wind_speed_unit: "km/h" } }), "0°, sunny, wind 35 km/h");
  const hass = { states: { "sensor.r": state(100, "mi"), "device_tracker.a": { state: "driving", last_updated: new Date(NOW).toISOString(), attributes: { speed: 50, speed_unit: "km/h" } } } };
  assert.equal(L.carView(hass, { name: "Car", battery: null, range: "sensor.r" }).range, "161 km");
  assert.equal(L.personNote(L.readPerson(hass, { id: "a", name: "Sam", entity: "device_tracker.a", tracker: null }, [], NOW), NOW, ZONE), "50 km/h");
});

test("money without small units is written in full", () => {
  settle("en", "JP", "JPY");
  assert.deepEqual([L.cash(431), L.money(0.4), rate(31.24, "JPY/kWh")], ["¥431", "¥0", "¥31.2"]);
  const slots = L.priceSlots([state("x", null, { rates: [{ start: "2026-12-27T18:00:00Z", end: "2026-12-27T19:00:00Z", value_inc_vat: 31.24 }] })], NOW);
  assert.equal(slots[0].price, 31.24);
  settle("nb", "NO", "NOK");
  assert.deepEqual([rate(1.254, "NOK/kWh"), rate(1.254, "kr/kWh"), rate(125.4, "øre/kWh")], Array(3).fill("125,4 øre"));
});

test("the reader's own settings win over their language", () => {
  settle("en-GB", "GB", "GBP", { time_format: "12", number_format: "decimal_comma", first_weekday: "saturday" });
  assert.equal(spaces(L.clock(NOW, ZONE)).toLowerCase(), "6:04 pm");
  assert.equal(L.degrees(14.5), "14,5°");
  assert.equal(L.waterWeek(null, 1, NOW, ZONE).days[0].label, "Sat");
  settle("en", "US", "USD", { time_format: "24" });
  assert.equal(L.clock(NOW, ZONE), "18:04");
});

test("the sensor's unit decides what its number means", () => {
  settle("en-GB", "GB", "GBP");
  assert.deepEqual([rate(27.4, "p/kWh"), rate(0.274, "GBP/kWh"), rate(0.274, "£/kWh"), rate(274, "GBP/MWh")], Array(4).fill("27.4p"));
  assert.equal(rate(27.4), "27.4"); // No unit, so no guess.
  assert.equal(rate(3, "stars"), "3 stars");
  assert.deepEqual(L.costView(state(77, "p")), { value: 0.77, brief: "77p", full: "£0.77" });
  assert.deepEqual(L.costView(state(0.77)), { value: null, brief: "0.77", full: "0.77" });
  assert.equal(L.costView(state("unavailable", "GBP")).full, "–");
  // Home Assistant says EUR until somebody changes it.
  const home = new FakeHome({ now: NOW, config: { currency: "EUR" } });
  assert.match(words(page(home, "energy")), /£0\.77.*£0\.29/);
});

test("odd settings never stop the page", () => {
  for (const [locale, config] of [[undefined, undefined], [{ language: "not a language" }, { currency: "??" }], [{ language: "ar" }, { country: "EG", currency: "EGP" }], [{ language: "zh-Hans" }, {}], [{ language: "es-419" }, { country: "MX", currency: "MXN" }]]) {
    L.useHome({ states: {}, locale, config });
    for (const said of [L.clock(NOW, undefined), L.longDate(NOW, undefined), L.cash(1.2), L.priceText(3)]) assert.ok(said && !/undefined|null|NaN/.test(said), said);
  }
});

/* ---------- Little or nothing chosen ---------- */

test("tabs with nothing to show are known", () => {
  const empty = (home) => [...L.emptyTabs(home.view().layout)];
  assert.deepEqual(empty(new FakeHome({ now: NOW })), []);
  assert.deepEqual(empty(new FakeHome({ now: NOW, blank: true })), TABS);
  const people = new FakeHome({ now: NOW });
  people.layout.rooms = [{ ...people.layout.rooms[0], temperature: null, humidity: null, controls: [] }];
  people.layout.slots = Object.fromEntries(Object.keys(people.layout.slots).map((key) => [key, null]));
  people.layout.devices = [];
  assert.deepEqual(empty(people), ["rooms", "energy"]);
  people.layout.slots.demand = { id: null, entity_id: "sensor.demand" };
  assert.deepEqual(empty(people), ["rooms"]);
  for (const section of people.layout.sections) section.visible = false;
  assert.deepEqual(empty(people), ["home", "rooms"]);
  // Something that has gone from Home Assistant is nothing to show.
  const gone = new FakeHome({ now: NOW });
  gone.states = {};
  assert.deepEqual(empty(gone), TABS);
});

test("a blank page asks an administrator to choose, and shows no empty cards", () => {
  const home = new FakeHome({ now: NOW, blank: true });
  for (const tab of TABS) {
    const html = page(home, tab);
    assert.match(html, /data-do="edit">Choose what to show</, tab);
    assert.equal(html.split('class="card').length, 2, tab);
    const guest = page(home, tab, false);
    assert.ok(!guest.includes('data-do="edit"') && guest.includes("An administrator can choose"), tab);
  }
});

test("only what was chosen is shown", () => {
  const home = without(new FakeHome({ now: NOW }), "cost_gas", "rates_today", "rates_tomorrow", "forecast", "parcel", "bin", "water_meter", "water_flow", "water_time", "water_problem", "water_camera");
  home.layout.cars = [];
  const first = words(page(home, "home"));
  for (const word of ["Gas", "No prices yet", "Heating forecast", "Parcel", "Next bin", "Water", "Cars", "Meter offline"]) assert.ok(!first.includes(word), word);
  for (const word of ["Electricity 27.4p Rate now", "Household", "Living Room", "Mode"]) assert.ok(first.includes(word), `${word} in ${first}`);
  home.layout.slots.use_gas = null;
  const energy = words(page(home, "energy"));
  for (const word of ["Gas", "Water", "Cheapest", "No prices"]) assert.ok(!energy.includes(word), word);
  assert.match(energy, /Using now 206 W.*Price now 27\.4p/);
  const flow = without(new FakeHome({ now: NOW }), "water_meter", "water_camera");
  assert.match(words(page(flow, "home")), /Water Not running/);
  assert.ok(!words(page(flow, "energy")).includes("offline"));
});
