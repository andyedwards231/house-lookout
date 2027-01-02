// Tapping a person, and the colours of the electricity rate.
import assert from "node:assert/strict";
import test from "node:test";
import { amount, unnamed } from "../custom_components/house_lookout/frontend/edit.js";
import { priceBars, rateTone, statusItems, useHome } from "../custom_components/house_lookout/frontend/logic.js";
import { HouseLookoutPage } from "../custom_components/house_lookout/frontend/panel.js";
import { pageView } from "../custom_components/house_lookout/frontend/views.js";
import { FAMILY, FakeHome } from "../preview/fake.js";

const NOW = Date.UTC(2026, 11, 29, 12);
const newHome = () => new FakeHome({ now: NOW, family: structuredClone(FAMILY) });
const context = (home, ui = {}) => ({ hass: home.hass, layout: home.view().layout, now: NOW, zone: "Europe/London", admin: true, ui: { tab: "home", connected: true, pending: {}, badPictures: new Map(), map: "loading", problems: 0, ...ui } });

test("everyone on the Home page can be tapped, as tiles or on the clock", () => {
  for (const look of ["tiles", "clock"]) {
    const home = newHome();
    home.layout.household = look;
    const html = pageView(context(home));
    for (const [id] of FAMILY) assert.ok(html.includes(`data-do="person" data-value="${id}"`), `${look} ${id}`);
  }
});

/** The real map code, with a pretend page around it. */
function pageOf(home) {
  const said = [];
  const made = [];
  const page = Object.create(HouseLookoutPage.prototype);
  Object.assign(page, {
    _ui: context(home).ui, _hass: home.hass, _layout: home.view().layout, _root: { classList: { contains: () => false } }, _guard: { moved() {} },
    _body: { querySelector: (what) => (what.includes("map") ? { replaceChildren() {} } : null) },
    _context: () => context(home), _set(changes) { Object.assign(page._ui, changes); }, _paint() {}, _fetch() {}, _say: (words) => said.push(words), _mapDrawn: async () => {},
  });
  globalThis.window = { scrollTo() {}, loadCardHelpers: async () => ({ createCardElement: (config) => { made.push(config); return { remove() {} }; } }) };
  globalThis.customElements ??= { whenDefined: async () => {}, get: () => true, define() {} };
  return { page, said, made, tick: () => new Promise((done) => setTimeout(done, 5)) };
}

test("a tap opens the map at that person, and everyone else stays on it", async () => {
  const home = newHome();
  const { page, said, made, tick } = pageOf(home);
  page._do_person({ value: "robin" });
  await tick();
  assert.equal(page._ui.tab, "map");
  assert.equal(page._ui.map, "ready");
  const [map] = made;
  assert.equal(map.entities.length, FAMILY.length);
  assert.deepEqual(map.entities.filter((each) => each.focus !== false).map((each) => each.name), ["Robin"]);
  assert.ok(map.default_zoom > 14);
  assert.match(pageView(context(home, page._ui)), /class="spot"><p><b>Robin<\/b>.*Show everyone/);
  page._do_tab({ value: "map" });
  await tick();
  assert.ok(made[1].entities.every((each) => !("focus" in each)) && !("default_zoom" in made[1]), "then everyone");
  assert.ok(!pageView(context(home, page._ui)).includes('class="spot"'));
  page._do_tab({ value: "map" });
  await tick();
  assert.equal(made.length, 2, "nothing to open again");
  assert.deepEqual(said, []);
});

test("someone without a location isn’t looked for", async () => {
  const home = newHome();
  delete home.states["device_tracker.life360_sam"].attributes.latitude;
  const { page, said, made, tick } = pageOf(home);
  page._do_person({ value: "sam" });
  await tick();
  assert.match(said[0], /^Sam isn’t sharing/);
  assert.ok(made[0].entities.every((each) => !("focus" in each)));
});

test("the rate is green below one price and red above another", () => {
  const limits = { low: 10, high: 25 };
  assert.deepEqual([9.99, 10, 17, 25, 25.01, null].map((price) => rateTone(price, limits)), ["cheap", "", "", "", "red", ""]);
  assert.equal(rateTone(-2, { low: 0, high: null }), "cheap");
  assert.equal(rateTone(90, { low: 0, high: null }), "");
  assert.equal(rateTone(90, { low: null, high: null }), "");
  const home = newHome();
  const rate = (value, unit) => { home.set("sensor.rate", value, { unit_of_measurement: unit }); useHome(home.hass, home.view().layout); return statusItems(home.hass, { rate: "sensor.rate" }, [], NOW, "", limits)[0].tone; };
  assert.deepEqual([rate("0.07", "GBP/kWh"), rate("27.4", "p/kWh"), rate("15", "p/kWh"), rate("unavailable", "p/kWh")], ["cheap", "red", "", ""]);
});

test("the price chart follows the same limits once they are set", () => {
  const slots = [5, 15, 22, 30].map((price, i) => ({ price, start: NOW + i * 3_600_000, end: NOW + (i + 1) * 3_600_000 }));
  assert.deepEqual(priceBars(slots, NOW, { low: 10, high: 25 }).bars.map((bar) => bar.tone), ["free", "mid", "mid", "high"]);
  assert.deepEqual(priceBars(slots, NOW, { low: null, high: null }).bars.map((bar) => bar.tone), ["mid", "mid", "high", "high"]);
});

test("rates can be typed as nothing or less, and have to be the right way round", () => {
  assert.deepEqual(["", "0", "-1,5", "7.5", "x"].map((typed) => amount(typed, true)), [null, 0, -1.5, 7.5, undefined]);
  assert.equal(amount("0"), undefined, "water is never free");
  const draft = { ...newHome().layout, rate_limits: { low: 30, high: 10 } };
  assert.match(unnamed(draft), /higher price/);
  assert.equal(unnamed({ ...draft, rate_limits: { low: 10, high: null } }), null);
});
