// The page's own reasoning. Run with: node --test tests/*.test.mjs
import assert from "node:assert/strict";
import test from "node:test";
import * as L from "../custom_components/house_lookout/frontend/logic.js";

const ZONE = "Europe/London";
const at = (value) => Date.parse(value);
const NOW = at("2026-12-27T18:04:00Z");
const ago = (minutes) => new Date(NOW - minutes * L.MINUTE).toISOString();
const state = (id, value, attributes = {}, changed = ago(60)) => ({ entity_id: id, state: String(value), attributes, last_changed: changed, last_updated: changed });
const home = (...states) => ({ states: Object.fromEntries(states.map((each) => [each.entity_id, each])), config: { country: "GB", currency: "GBP", unit_system: { length: "km" } }, locale: { language: "en-GB" }, themes: { darkMode: false } });

L.useHome(home());
test.afterEach(() => L.useHome(home()));

/* ---------- Words and numbers ---------- */

test("escapes everything that could be markup", () => {
  assert.equal(L.esc(`<img src=x onerror="a('b')">&`), "&lt;img src=x onerror=&quot;a(&#39;b&#39;)&quot;&gt;&amp;");
  assert.equal(L.esc(null), "");
});

test("text that is not a number is never zero", () => {
  for (const value of ["", " ", null, undefined, "unavailable", "unknown", true, [], "NaN", Infinity]) assert.equal(L.num(value), null, String(value));
  assert.equal(L.num("0"), 0);
  assert.equal(L.degrees(null), "–");
  assert.equal(L.degrees(-0.04), "0.0°");
  assert.equal(L.priceText(-4.4), "−4.4p");
  assert.equal(L.money(0.77), "77p");
  assert.equal(L.money(0.999), "£1.00");
  assert.equal(L.money(1.2), "£1.20");
  assert.equal(L.cash(-1.2), "−£1.20");
  assert.equal(L.watts(1530), "1.5 kW");
  assert.equal(L.watts(0.2, "kW"), "200 W");
});

test("only safe pictures are used", () => {
  for (const bad of ["javascript:alert(1)", "http://a.example/x.png", "//a.example/x", "data:image/png;base64,xx", "https://user:pw@a.example/x", "/\\a.example/x", "", null, 5]) assert.equal(L.safePicture(bad), null, String(bad));
  assert.equal(L.safePicture("/api/image/serve/1/512x512"), "/api/image/serve/1/512x512");
  assert.equal(L.safePicture("https://a.example/x.png"), "https://a.example/x.png");
  assert.equal(L.safePicture("/api/x", { hassUrl: (path) => `https://home.example${path}` }), "https://home.example/api/x");
});

/* ---------- Time ---------- */

test("times are in Home Assistant's zone, whatever the tablet's is", () => {
  assert.equal(L.clock(at("2026-07-01T23:30:00Z"), ZONE), "00:30");
  assert.equal(L.longDate(at("2026-07-01T23:30:00Z"), ZONE), "Thursday 2 July");
  assert.equal(L.clock(NOW, "America/New_York"), "13:04");
});

test("days are 23 and 25 hours long when the clocks change", () => {
  const length = (time) => (L.startOfDay(at(time), ZONE, 1) - L.startOfDay(at(time), ZONE)) / L.HOUR;
  assert.equal(length("2027-03-28T12:00:00Z"), 23);
  assert.equal(length("2026-10-25T12:00:00Z"), 25);
  assert.equal(length("2026-12-27T12:00:00Z"), 24);
});

test("arrival is a time today, a weekday this week, then a date", () => {
  assert.equal(L.when(at("2026-12-27T00:00:00Z"), NOW, ZONE), "00:00");
  assert.equal(L.when(at("2026-12-26T23:59:00Z"), NOW, ZONE), "Sat");
  assert.equal(L.when(at("2026-12-21T00:00:00Z"), NOW, ZONE), "Mon");
  assert.equal(L.when(at("2026-12-20T23:59:00Z"), NOW, ZONE), "20 Dec");
  assert.equal(L.when(null, NOW, ZONE), "");
});

test("hour labels stay on the right hour across a clock change", () => {
  const start = at("2027-03-27T20:00:00Z");
  const marks = L.hourMarks(start, start + L.DAY, ZONE);
  assert.deepEqual(marks.map((mark) => mark.label), ["Midnight", "06:00", "Noon", "18:00"]);
  assert.equal(marks[0].at * 24, 4);
  assert.equal(Math.round(marks[1].at * 24), 9); // Five real hours after midnight.
});

/* ---------- Electricity ---------- */

const slots = (start, prices) => prices.map((price, i) => ({ start: new Date(start + i * 30 * L.MINUTE).toISOString(), end: new Date(start + (i + 1) * 30 * L.MINUTE).toISOString(), value_inc_vat: price / 100 }));
const rates = (id, start, prices) => state(id, "x", { rates: slots(start, prices) });

test("prices join today and tomorrow, and stop at 24 hours", () => {
  const today = rates("event.a", at("2026-12-27T00:00:00Z"), Array(48).fill(20));
  const tomorrow = rates("event.b", at("2026-12-28T00:00:00Z"), Array(46).fill(-3));
  const found = L.priceSlots([today, tomorrow, today, undefined, state("event.c", "unavailable", today.attributes)], NOW);
  assert.equal(found.length, 49); // The current half hour, then up to this time tomorrow.
  assert.equal(new Date(found[0].start).toISOString(), "2026-12-27T18:00:00.000Z");
  assert.equal(L.priceNote(found, NOW, ZONE), "Free or paid, 00:00 to 18:30");
  assert.equal(L.nextRate(found, NOW).price, 20);
});

test("missing prices leave a gap, not a zero", () => {
  const found = L.priceSlots([rates("event.a", at("2026-12-27T00:00:00Z"), Array(48).fill(20))], NOW);
  const chart = L.priceBars(found, NOW);
  assert.equal(chart.bars.length, 12);
  assert.equal(chart.until, at("2026-12-28T00:00:00Z"));
  assert.equal(chart.end, at("2026-12-28T18:00:00Z"));
  assert.equal(L.priceBars([], NOW), null);
  assert.deepEqual(L.priceSlots([state("event.a", "x", { rates: [null, {}, { start: "x", end: "y", value_inc_vat: "" }] })], NOW), []);
});

test("bars above and below zero meet at the same line", () => {
  const { bars } = L.priceBars(L.priceSlots([rates("event.a", at("2026-12-27T18:00:00Z"), [30, -10, 0, 10])], NOW), NOW);
  const zero = bars[0].top + bars[0].height;
  assert.ok(Math.abs(bars[1].top - zero) < 1e-9 && bars[1].top + bars[1].height <= 100.0001 && bars[0].top >= 0);
  assert.deepEqual(bars.map((bar) => bar.tone), ["high", "free", "free", "mid"]);
});

test("price slots work through both clock changes", () => {
  for (const [day, count] of [["2027-03-28", 46], ["2026-10-25", 50]]) {
    const start = L.startOfDay(at(`${day}T12:00:00Z`), ZONE);
    const found = L.priceSlots([rates("event.a", start, Array(count).fill(5))], start);
    assert.equal(found.length, Math.min(48, count));
    assert.ok(found.every((slot, i) => i === 0 || slot.start === found[i - 1].end));
  }
});

test("the rate now falls back to the price list and keeps its unit", () => {
  const list = L.priceSlots([rates("event.a", at("2026-12-27T18:00:00Z"), [27.4])], NOW);
  assert.equal(L.rateNow(state("sensor.r", 12.5, { unit_of_measurement: "p/kWh" }), list, NOW), 12.5);
  assert.equal(L.rateNow(state("sensor.r", 0.125, { unit_of_measurement: "GBP/kWh" }), list, NOW), 12.5);
  assert.equal(L.rateNow(state("sensor.r", "unavailable"), list, NOW), 27.4);
  assert.equal(L.rateNow(undefined, [], NOW), null);
});

/* ---------- Water ---------- */

const point = (time, value) => ({ time: at(time), value });

test("water today and this week come from the readings", () => {
  const week = L.waterWeek([point("2026-12-20T20:00:00Z", 100), point("2026-12-22T12:00:00Z", 100.5), point("2026-12-26T12:00:00Z", 101)], 101.25, NOW, ZONE);
  assert.deepEqual(week.days.map((day) => day.label), ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"]);
  assert.deepEqual(week.days.map((day) => day.value), [0, 0.5, 0, 0, 0, 0.5, 0.25]);
  assert.equal(week.today, 0.25);
  assert.equal(week.week, 1.25);
});

test("missing water history is a dash, never an invented number", () => {
  for (const points of [null, []]) {
    const week = L.waterWeek(points, 101, NOW, ZONE);
    assert.equal(week.today, null);
    assert.equal(week.week, null);
    assert.ok(week.days.every((day) => day.value === null));
  }
  const partial = L.waterWeek([point("2026-12-26T12:00:00Z", 100), point("2026-12-26T20:00:00Z", 101)], 102, NOW, ZONE);
  assert.equal(partial.today, 1);
  assert.equal(partial.week, null);
  assert.equal(partial.days[5].value, null);
});

test("a misread digit and a new meter do not invent use", () => {
  const spike = L.waterWeek([point("2026-12-20T20:00:00Z", 100), point("2026-12-27T09:00:00Z", 900), point("2026-12-27T10:00:00Z", 100.2)], 100.3, NOW, ZONE);
  assert.ok(Math.abs(spike.today - 0.3) < 1e-9);
  const changed = L.waterWeek([point("2026-12-20T20:00:00Z", 900), point("2026-12-27T09:00:00Z", 900.5), point("2026-12-27T10:00:00Z", 0)], 0.2, NOW, ZONE);
  assert.ok(Math.abs(changed.today - 0.7) < 1e-9);
});

test("history in both of Home Assistant's shapes is read", () => {
  assert.deepEqual(L.historyPoints([{ s: "2", lu: 20 }, { s: "unavailable", lu: 15 }, { state: "1", last_changed: "1970-01-01T00:00:10Z" }]), [{ value: 1, time: 10_000 }, { value: 2, time: 20_000 }]);
});

test("the water meter's state is honest", () => {
  const ids = { water_meter: "sensor.m", water_problem: "binary_sensor.p", water_flow: "sensor.f", water_time: "sensor.t" };
  const look = (meter, problem, flow, read) => L.waterStatus(home(state("sensor.m", meter), state("binary_sensor.p", problem), state("sensor.f", flow), state("sensor.t", read)), ids, NOW, ZONE);
  assert.equal(look(84, "off", 0, ago(1)).short, "Not running, meter OK");
  assert.equal(look(84, "off", 0.02, ago(1)).short, "Running, meter OK");
  assert.equal(look(84, "on", 0, ago(1)).short, "Check the meter");
  assert.equal(look(84, "unavailable", 0, ago(1)).short, "Not running, status not known");
  assert.equal(look("unavailable", "off", 0, ago(1)).short, "Meter offline");
  const late = look(84, "off", 0, ago(64));
  assert.deepEqual([late.short, late.flow, late.warn], ["Not read since 17:00", null, true]);
});

/* ---------- People ---------- */

const zone = (id, name) => state(id, 0, { friendly_name: name });
const PLACES = [{ zone: "zone.harbour_house", name: "Harbour" }];
const tracker = (name, place, extra = {}) => state(`device_tracker.life360_${name}`, place, { friendly_name: `Life360 ${name}`, last_seen: ago(1), at_loc_since: ago(200), battery_level: 45, battery_charging: false, driving: false, speed: 0, ...extra });
const person = (name, extra = {}) => ({ id: name, name: null, entity: `device_tracker.life360_${name}`, tracker: null, ...extra });
const read = (states, who) => L.readPerson(home(zone("zone.harbour_house", "Harbour House"), ...states), who, PLACES, NOW);

test("a person at a place, with the panel's own name for it", () => {
  const seen = read([tracker("sam", "Harbour House")], person("sam"));
  assert.deepEqual([seen.kind, seen.place, seen.name, seen.initial, seen.battery], ["place", "Harbour", "sam", "S", 45]);
  assert.equal(L.personNote(seen, NOW, ZONE), "14:44"); // The earlier of the two times.
});

test("driving shows a speed in mph", () => {
  const seen = read([tracker("sam", "not_home", { driving: true, speed: 67.6 })], person("sam"));
  assert.deepEqual([seen.kind, L.personNote(seen, NOW, ZONE)], ["driving", "42 mph"]);
  const quiet = read([tracker("sam", "driving", { speed: null })], person("sam"));
  assert.equal(L.personNote(quiet, NOW, ZONE), "No speed");
});

test("a report goes stale at exactly two hours, even while driving", () => {
  assert.equal(read([tracker("sam", "Harbour House", { last_seen: ago(119) })], person("sam")).kind, "place");
  const stale = read([tracker("sam", "Harbour House", { last_seen: ago(120), driving: true })], person("sam"));
  assert.deepEqual([stale.kind, stale.place, L.personNote(stale, NOW, ZONE)], ["stale", "Harbour", "16:04"]);
});

test("a missing or unavailable tracker is no location, never home", () => {
  for (const states of [[], [tracker("sam", "unavailable")], [tracker("sam", "home", { last_seen: null })]]) {
    const seen = read(states, person("sam"));
    assert.deepEqual([seen.kind, seen.place, seen.battery], ["missing", null, null]);
  }
});

test("the person's picture comes first, then the tracker's", () => {
  const own = state("person.sam", "home", { friendly_name: "Sam", entity_picture: "/api/image/serve/a/512x512", source: "device_tracker.life360_sam" });
  const phone = tracker("sam", "home", { entity_picture: "https://pictures.example/a.jpg" });
  const who = { id: "sam", name: null, entity: "person.sam", tracker: "device_tracker.life360_sam" };
  assert.deepEqual(read([own, phone], who).pictures, ["/api/image/serve/a/512x512", "https://pictures.example/a.jpg"]);
  assert.deepEqual(read([{ ...own, attributes: { ...own.attributes, entity_picture: "javascript:x" } }, phone], who).pictures, ["https://pictures.example/a.jpg"]);
  assert.deepEqual(read([tracker("billie", "home")], person("billie")).pictures, []);
  assert.equal(read([own, phone], { ...who, tracker: null }).tracker, "device_tracker.life360_sam");
});

test("someone parked at a known place is there, whatever Life360 still says", () => {
  const sam = (place, extra) => read([tracker("sam", place, extra)], person("sam"));
  assert.deepEqual([sam("Work", { driving: true, speed: 0 }).kind, sam("Work", { driving: true, speed: 0 }).place], ["place", "Work"]);
  assert.equal(sam("Work", { driving: true, speed: 30 }).kind, "driving");
  assert.equal(sam("Work", { driving: true, speed: null }).kind, "driving");
  const lights = sam("not_home", { driving: true, speed: 0 });
  assert.deepEqual([lights.kind, L.personTile(lights, NOW, ZONE)[0]], ["driving", "Stopped"]);
});

test("a tile says where someone is, how far away, and how old that is", () => {
  const at = { latitude: 51.5, longitude: -0.12 };
  const tile = (place, extra) => L.personTile(read([state("zone.home", 0, at), tracker("sam", place, extra)], person("sam")), NOW, ZONE);
  const there = { latitude: 51.6, longitude: -0.12 }; // 11.1 km, or 6.9 miles.
  assert.deepEqual(tile("not_home", { ...there, driving: true, speed: 67.6 }), ["42 mph", "7 mi away"]);
  for (const [address, street] of [["75-95 High Street, England", "High Street"], ["12a Mill Lane", "Mill Lane"], ["High Street, England", "High Street"], ["", "Out"], [null, "Out"], [7, "Out"]]) assert.deepEqual(tile("not_home", { ...there, address }), [street, "7 mi away"]);
  assert.deepEqual(tile("not_home", { latitude: null }), ["Out", ""]);
  assert.equal(tile("home", at)[0], "Home");
  assert.match(tile("home", at)[1], /^\d\d:\d\d$/);
  assert.deepEqual(tile("Work", { last_seen: ago(200) }), ["Work", "3 h ago"]);
  assert.match(tile("Work", { last_seen: ago(3000) })[1], /^Seen /);
  assert.deepEqual(L.personTile(read([], person("sam")), NOW, ZONE), ["No location", ""]);
});

test("how many are home never says nobody without knowing", () => {
  const one = (kind, place = null) => ({ kind, place });
  const say = (...people) => L.homeCount(people, [{ zone: "zone.home", name: "The Nest" }]);
  assert.equal(say(one("place", "the nest"), one("place", "The Nest")), "Everyone’s home");
  assert.equal(say(one("place", "The Nest"), one("driving")), "1 of 2 home");
  assert.equal(say(one("away"), one("driving"), one("place", "Work")), "Nobody’s home");
  assert.equal(say(one("away"), one("missing")), "0 of 2 home");
  assert.equal(say(one("away"), one("stale", "The Nest")), "0 of 2 home");
});

test("a low battery is one at 20% or less that isn't charging", () => {
  assert.deepEqual([[20, false], [21, false], [5, true], [null, false]].map(([battery, charging]) => L.lowBattery({ battery, charging })), [true, false, false, false]);
});

/* ---------- The family clock ---------- */

const someone = (id, kind, place = null) => ({ id, kind, place });
const homeAt = (id) => someone(id, "place", "Home");
const spotsOf = (clock) => Object.fromEntries(Object.entries(clock.hands).map(([id, hand]) => [id, hand.spot]));

test("each hand points inside its own place, and faces never overlap", () => {
  const where = [["place", "Home"], ["place", "Work"], ["place", "School"], ["driving"], ["away"], ["missing"]];
  for (let crowd = 1; crowd <= 10; crowd += 1) for (const [kind, place] of where) {
    const people = Array.from({ length: crowd }, (_, i) => someone(`p${i}`, kind, place));
    const { spots, hands } = L.familyClock(null, people, [{ zone: "zone.work", name: "Work" }, { zone: "zone.school", name: "School" }]);
    assert.ok(Math.abs(spots.reduce((sum, spot) => sum + spot.width, 0) - 360) < 1);
    const points = Object.values(hands).map(({ spot, angle, reach, face }) => {
      const { middle, width } = spots.find((each) => each.key === spot);
      assert.ok(Math.abs(angle - middle) < width / 2, `${kind} ${crowd}`);
      return [reach * Math.sin((angle * Math.PI) / 180), reach * Math.cos((angle * Math.PI) / 180), face];
    });
    points.forEach(([x, y, face], i) => points.slice(i + 1).forEach(([a, b]) => assert.ok(Math.hypot(x - a, y - b) >= face * 0.98, `${kind} ${crowd}`)));
  }
});

test("hands turn the short way, with an extra turn for coming home, and stay still otherwise", () => {
  const places = [{ zone: "zone.work", name: "Work" }];
  const at = (old, ...people) => L.familyClock(old, people, places);
  const first = at(null, someone("a", "driving"));
  assert.ok(Math.abs(at(first, someone("a", "driving")).hands.a.angle - first.hands.a.angle) < 0.01);
  const back = at(first, homeAt("a"));
  assert.ok(Math.abs(back.hands.a.angle - first.hands.a.angle) >= 180);
  assert.equal(((back.hands.a.angle % 360) + 360) % 360, 0);
  assert.equal(at(back, homeAt("a")).hands.a.angle, back.hands.a.angle);
  const out = at(back, someone("a", "missing"));
  assert.ok(Math.abs(out.hands.a.angle - back.hands.a.angle) <= 180);
});

test("places stay where they are on the clock, and a place that doesn’t fit counts as out", () => {
  const visit = (old, name) => L.familyClock(old, [someone("a", "place", name)], []);
  const gym = visit(null, "Gym");
  const later = L.familyClock(gym, [homeAt("a")], []);
  assert.deepEqual(later.spots.map((spot) => spot.name), ["Home", "Gym", "Driving", "Out", "No location"]);
  const many = ["One", "Two", "Three", "Four", "Five"].map((name) => someone(name, "place", name));
  const full = L.familyClock(null, many, []);
  assert.equal(full.spots.length, 8);
  assert.deepEqual(spotsOf(full), { One: "place:one", Two: "place:two", Three: "place:three", Four: "place:four", Five: "out" });
  // A place with someone there takes the room of one that is empty.
  const named = ["A", "B", "C", "D"].map((name) => ({ zone: `zone.${name}`, name }));
  assert.equal(spotsOf(L.familyClock(null, [someone("a", "place", "Gym")], named)).a, "place:gym");
  // Home may have been given another name.
  assert.equal(spotsOf(L.familyClock(null, [someone("a", "place", "The nest")], [{ zone: "zone.home", name: "The nest" }])).a, "home");
});

/* ---------- Rooms ---------- */

const control = (entity, extra = {}) => ({ id: "c", name: "Thing", entity, style: "toggle", light: entity.startsWith("light."), details: [], ...extra });
const view = (item, ...states) => L.controlView(home(...states), item, NOW, ZONE);

test("offline is never off, zero or healthy", () => {
  for (const states of [[], [state("light.a", "unavailable")], [state("light.a", "unknown")]]) {
    const seen = view(control("light.a", { style: "slider" }), ...states);
    assert.deepEqual([seen.offline, seen.on, seen.sub], [true, false, "Not responding"]);
  }
  const hass = home(state("light.a", "unavailable"), state("sensor.t", "unavailable"));
  const room = { id: "r", name: "R", temperature: "sensor.t", humidity: null, light_level: null, controls: [control("light.a")] };
  const seen = L.roomView(hass, room);
  assert.deepEqual([seen.temperature, seen.say, seen.lit], [null, "Thing offline", false]);
  assert.equal(L.weatherLine(undefined), "Weather offline");
  assert.equal(L.heatingText(undefined, state("climate.a", "unavailable")), "Offline");
  assert.equal(L.carView(hass, { name: "Car", battery: "sensor.t", range: null }).offline, true);
  assert.equal(L.detailText(hass, { entity: "sensor.t", label: "Tablet" }), "Tablet offline");
  assert.deepEqual(L.statusItems(home(), { mode: "input_select.m", demand: "sensor.d", climate: "climate.c", parcel: "sensor.p", bin: "sensor.b" }, [], NOW).map((item) => item.value), Array(5).fill("Offline"));
});

test("a fan that is off is at zero, and speeds snap to the real ones", () => {
  const fan = (value) => state("fan.a", value, { percentage: 16, percentage_step: 100 / 6, supported_features: 1 });
  assert.equal(view(control("fan.a", { style: "slider" }), fan("off")).level, 0);
  assert.equal(view(control("fan.a", { style: "slider" }), fan("on")).level, 16);
  assert.deepEqual([0, 1, 40, 57, 100].map((value) => L.snap(value, 100 / 6)), [0, 17, 33, 50, 100]);
  assert.equal(view(control("fan.a", { style: "slider" }), state("fan.a", "on", { supported_features: 0 })).kind, "toggle");
});

test("the right service is called for each control", () => {
  const heat = state("climate.a", "off", { hvac_modes: ["fan_only", "heat", "off"], temperature: 18 });
  const call = (item, want, ...states) => L.command(view(item, ...states), want, states[0]);
  assert.deepEqual(call(control("climate.a"), true, heat), ["climate", "set_hvac_mode", { entity_id: "climate.a", hvac_mode: "heat" }]);
  assert.deepEqual(call(control("climate.a", { style: "target" }), 19.5, heat), ["climate", "set_temperature", { entity_id: "climate.a", temperature: 19.5 }]);
  assert.deepEqual(call(control("number.a", { style: "target" }), 16, state("number.a", 15)), ["number", "set_value", { entity_id: "number.a", value: 16 }]);
  const lamp = state("light.a", "on", { supported_color_modes: ["brightness"], brightness: 128 });
  assert.deepEqual(call(control("light.a", { style: "slider" }), 40, lamp), ["light", "turn_on", { entity_id: "light.a", brightness_pct: 40 }]);
  assert.deepEqual(call(control("light.a", { style: "slider" }), 0, lamp), ["light", "turn_off", { entity_id: "light.a" }]);
  assert.deepEqual(call(control("switch.a"), true, state("switch.a", "off")), ["switch", "turn_on", { entity_id: "switch.a" }]);
});

test("all lights off means only the lights shown, and each once", () => {
  const hass = home(state("light.a", "on"), state("switch.b", "on"), state("switch.c", "on"), state("light.elsewhere", "on"));
  const rooms = [{ controls: [control("light.a"), control("switch.b", { light: true }), control("switch.c")] }, { controls: [control("light.a")] }];
  assert.deepEqual(L.lightsOn(hass, rooms), ["light.a", "switch.b"]);
});

/* ---------- The rest ---------- */

test("the forecast needs real points and knows the overnight low", () => {
  const rows = Array.from({ length: 289 }, (_, i) => ({ datetime: new Date(NOW + i * 5 * L.MINUTE).toISOString(), temperature: 14 - (i === 100 ? 1 : 0), outdoor_temperature: null, target_temperature: 13 }));
  const data = L.forecast(state("sensor.f", 14, { forecast: rows }), NOW, ZONE);
  assert.equal(data.overnight, 13);
  assert.ok(data.points.length <= 75);
  assert.equal(L.forecast(state("sensor.f", 14, { forecast: [{}, null] }), NOW, ZONE), null);
  assert.equal(L.forecast(state("sensor.f", "unavailable", { forecast: rows }), NOW, ZONE), null);
});

test("the forecast says when heat is expected, and only if it knows", () => {
  const rows = (heat) => Array.from({ length: 289 }, (_, i) => ({ datetime: new Date(NOW + i * 5 * L.MINUTE).toISOString(), temperature: 14, heating_demand_percent: heat(i) }));
  const look = (heat, now = NOW) => L.forecast(state("sensor.f", 14, { forecast: rows(heat) }), now, ZONE);
  const at = (i) => NOW + i * 5 * L.MINUTE;
  const two = look((i) => (i < 3 || (i >= 100 && i < 101) || i >= 280 ? 20 : 0));
  assert.deepEqual(two.heat, [{ start: at(0), end: at(3) }, { start: at(100), end: at(101) }, { start: at(280), end: at(288) }]);
  L.useHome(home(), null);
  const words = (heat) => L.heatWords(look(heat), NOW, ZONE);
  assert.match(words((i) => (i < 12 ? 20 : 0)), /^Heating until /);
  assert.match(words((i) => (i >= 12 ? 20 : 0)), /^Heating from /);
  assert.equal(words(() => 20), "Heating now");
  assert.equal(words(() => 0), "No heating expected");
  assert.equal(look(() => undefined).heat, null);
  assert.equal(words(() => undefined), "");
  assert.equal(L.heatWords(null, NOW, ZONE), "");
});

test("the heating is only coloured while it is really heating", () => {
  const climate = (value, extra = {}) => state("climate.a", value, { temperature: 19.5, ...extra });
  const asks = (value, percent) => state("sensor.h", value, { current_heating_demand_percent: percent });
  assert.equal(L.heatingNow(climate("heat", { hvac_action: "heating" })), true);
  assert.equal(L.heatingNow(climate("heat", { hvac_action: "idle" }), asks("high", 40)), false);
  assert.equal(L.heatingNow(climate("heat"), asks("high", 38)), true);
  assert.equal(L.heatingNow(climate("heat"), asks("high", 0)), false);
  assert.equal(L.heatingNow(climate("heat"), undefined, asks("14", 12)), true);
  for (const one of [undefined, climate("unavailable"), climate("off")]) assert.equal(L.heatingNow(one, asks("high", 38)), false);
  assert.equal(L.heatingNow(climate("heat"), asks("unavailable", 38)), false);
  const [tile] = L.statusItems(home(climate("heat"), asks("high", 38)), { climate: "climate.a", heating_status: "sensor.h" }, [], NOW);
  assert.deepEqual([tile.label, tile.value, tile.tone], ["Heating now", "High, 19.5°", "warm"]);
});

test("the electricity being used turns yellow, then red, above the chosen limits", () => {
  const limits = { high: 800, very_high: 1200 };
  const level = (value, unit = "W") => L.usageLevel(state("sensor.d", value, { unit_of_measurement: unit }), limits);
  assert.deepEqual([0, -500, 800, 801, 1200, 1201].map((value) => level(value)), ["", "", "", "hot", "hot", "red"]);
  assert.deepEqual([level(0.9, "kW"), level(1.3, "kW"), level("unavailable")], ["hot", "red", null]);
  assert.equal(L.usageLevel(state("sensor.d", 900), undefined), null);
});

test("a short burst of electricity doesn’t change the colour", () => {
  const first = L.steady(null, "", NOW);
  assert.deepEqual(first, { level: "", since: null });
  const burst = L.steady(first, "red", NOW);
  assert.deepEqual(burst, { level: "", since: NOW });
  assert.deepEqual(L.steady(burst, "", NOW + 10_000), first);
  // Moving between yellow and red doesn’t start the wait again.
  const still = L.steady(burst, "hot", NOW + 20_000);
  assert.deepEqual(still, burst);
  assert.deepEqual(L.steady(still, "red", NOW + L.USAGE_WAIT), { level: "red", since: null });
  assert.equal(L.steady({ level: "red", since: null }, null, NOW).level, null);
  assert.equal(L.steady({ level: null, since: null }, "hot", NOW).level, "hot");
});

test("colours follow Home Assistant, the sun, or neither", () => {
  const hass = { ...home(state("sun.sun", "below_horizon")), themes: { darkMode: false } };
  assert.deepEqual(["home_assistant", "auto", "light", "dark"].map((theme) => L.isDark(hass, theme)), [false, true, false, true]);
});

test("sections go where they fit, in the chosen order", () => {
  const all = ["status", "household", "rooms", "forecast", "energy", "water", "cars"].map((key) => ({ key, visible: true }));
  assert.deepEqual(L.arrange(all), { status: "top", left: ["household", "cars"], middle: ["rooms", "forecast"], right: ["energy", "water"] });
  assert.equal(L.arrange([...all.slice(1), all[0]]).status, "bottom");
  assert.equal(L.arrange(all.map((section) => ({ ...section, visible: false }))).status, null);
});
