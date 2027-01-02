// A room's last 24 hours: what is asked for, what is drawn, and what is never made up.
import assert from "node:assert/strict";
import test from "node:test";
import { HouseLookoutPage } from "../custom_components/house_lookout/frontend/panel.js";
import { changes, nearest, readingsOf, trend, trendKey, trendRequests } from "../custom_components/house_lookout/frontend/rooms.js";
import { pageView } from "../custom_components/house_lookout/frontend/views.js";
import { FAMILY, FakeHome } from "../preview/fake.js";

const NOW = Date.UTC(2026, 11, 29, 12);
const HOUR = 3_600_000;
const START = NOW - 24 * HOUR;
const context = (home, ui = {}) => ({ hass: home.hass, layout: home.view().layout, now: NOW, zone: "Europe/London", admin: true, ui: { tab: "rooms", room: null, connected: true, pending: {}, badPictures: new Map(), problems: 0, trends: new Map(), point: null, ...ui } });
const newHome = () => new FakeHome({ now: NOW, family: structuredClone(FAMILY) });
/** The real loading code, with a pretend page around it. */
function pageOf(home, room) {
  const page = Object.create(HouseLookoutPage.prototype);
  const asked = [];
  Object.assign(page, { _ui: context(home, { room }).ui, _layout: home.view().layout, _hass: { ...home.hass, callWS: (message) => { asked.push(message); return home.callWS(message); } }, _draw() {} });
  return { page, asked };
}
async function at(time, run) {
  const real = Date.now;
  Date.now = () => time;
  try { return await run(); } finally { Date.now = real; }
}

test("sensors and heating are read in their own ways", () => {
  const readings = [["temperature", "climate.hall"], ["humidity", "sensor.damp"]];
  const [plain, full] = trendRequests(readings, NOW);
  assert.deepEqual([plain.entity_ids, plain.no_attributes, plain.minimal_response], [["sensor.damp"], true, true]);
  assert.deepEqual([full.entity_ids, full.no_attributes, full.minimal_response, full.significant_changes_only], [["climate.hall"], false, false, false]);
  assert.equal(trendRequests([["temperature", "climate.hall"], ["humidity", "climate.hall"]], NOW)[0].entity_ids.length, 1);
  assert.deepEqual(changes([{ s: "heat", lu: 2, a: { current_temperature: 19.5 } }, { s: "unavailable", lu: 1, a: {} }, { s: "off", lu: 3, a: {} }], readings[0]), [{ value: null, time: 1000 }, { value: 19.5, time: 2000 }, { value: null, time: 3000 }]);
  assert.deepEqual(changes([{ s: "55", lu: 1 }, { s: "unknown", lu: 2 }], readings[1]).map((each) => each.value), [55, null]);
  assert.deepEqual(changes(undefined, readings[1]), []);
});

test("the line holds a reading until the next, averages quarters of an hour, and leaves gaps", () => {
  const found = trend([{ time: START, value: 10 }, { time: START + 6 * HOUR, value: 20 }, { time: START + 12 * HOUR, value: null }, { time: START + 18 * HOUR + 450_000, value: 14 }], 15, NOW);
  const near = (hour) => nearest({ ...found, line: found.line }, hour / 24).value;
  assert.deepEqual([near(1), near(7), near(23), near(24)], [10, 20, 14, 15]);
  assert.equal(found.line.filter((each) => each.value === null).length, 24);
  assert.deepEqual([found.low, found.high], [10, 20]);
  const half = trend([{ time: START, value: 10 }, { time: START + 450_000, value: 20 }], 20, NOW);
  assert.equal(half.line[0].value, 15, "half a quarter of each");
  const late = trend([{ time: NOW - 3 * HOUR, value: 12 }], 12, NOW);
  assert.equal(late.line[0].value, null, "nothing is made up before the first reading");
  assert.equal(trend([], 12, NOW), null);
  assert.equal(trend([{ time: START, value: null }], null, NOW), null);
});

test("short spikes count towards low and high", () => {
  const found = trend([{ time: START, value: 15 }, { time: NOW - HOUR, value: 25 }, { time: NOW - HOUR + 60_000, value: 15 }], 15, NOW);
  assert.equal(found.high, 25);
});

test("every room draws, whatever it has", async () => {
  await at(NOW, async () => {
    const home = newHome();
    for (const { id } of home.layout.rooms) {
      const { page, asked } = pageOf(home, id);
      const waiting = pageView(context(home, page._ui));
      await page._loadTrends();
      const html = pageView(context(home, page._ui));
      for (const each of [waiting, html]) assert.ok(!/undefined|NaN|\[object|null/.test(each), id);
      const count = readingsOf(page._layout.rooms.find((room) => room.id === id)).length;
      assert.equal(html.split('class="over"').length > count, true, id);
      assert.equal(html.split('data-trend="').length - 1, count, id);
      await page._loadTrends();
      assert.ok(asked.length <= 2, "not asked for again so soon");
    }
  });
});

test("a gap splits the line, and only the open room is asked for", async () => {
  await at(NOW, async () => {
    const home = newHome();
    const { page, asked } = pageOf(home, "garden");
    await page._loadTrends();
    assert.deepEqual(asked.flatMap((each) => each.entity_ids), ["sensor.garden_temperature"]);
    assert.equal(pageView(context(home, page._ui)).split('class="over"').length - 1, 2);
  });
});

test("when history can’t be read the numbers still show, and it is tried again in a minute", async () => {
  const home = newHome();
  home.forgetful = true;
  const { page, asked } = pageOf(home, "study");
  await at(NOW, () => page._loadTrends());
  const html = pageView(context(home, page._ui));
  assert.match(html, /No history right now/);
  assert.match(html, /14\.2°/);
  await at(NOW + 30_000, () => page._loadTrends());
  assert.equal(asked.length, 1);
  home.forgetful = false;
  await at(NOW + 61_000, () => page._loadTrends());
  assert.equal(asked.length, 2);
  assert.match(pageView(context(home, page._ui)), /class="over"/);
  assert.ok(!pageView({ ...context(home, page._ui), now: NOW + HOUR }).includes('class="over"'), "old records aren’t drawn as if they were new");
});

test("touching a chart says what it was then", async () => {
  await at(NOW, async () => {
    const home = newHome();
    const { page } = pageOf(home, "study");
    await page._loadTrends();
    const key = trendKey(["temperature", "sensor.study_temperature"]);
    const html = pageView(context(home, { ...page._ui, point: { key, at: 0.5 } }));
    assert.equal(html.split('class="at-time"').length - 1, 1);
    assert.match(html, /class="at-time"[^]*?(23:5\d|00:0\d), \d+\.\d°/);
  });
});
