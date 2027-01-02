// The markup of every page, and changes to the Edit draft, with the preview's pretend home.
import assert from "node:assert/strict";
import { readFile, readdir } from "node:fs/promises";
import test from "node:test";
import { STYLE } from "../custom_components/house_lookout/frontend/style.js";
import { choose, copy, dropProblem, editView, findEntities, linkArea, move, problemTitle, remove, unnamed } from "../custom_components/house_lookout/frontend/edit.js";
import { pageView } from "../custom_components/house_lookout/frontend/views.js";
import { FAMILY, FakeHome, ZONE } from "../preview/fake.js";

const NOW = Date.parse("2026-12-27T18:04:00Z");
const NASTY = `"><img src=x onerror=alert(1)>`;
const ui = (extra = {}) => ({ tab: "home", room: null, menu: false, connected: true, waiting: "", message: null, problems: 0, badPictures: new Map(), pending: {}, water: null, camera: null, map: "loading", editor: null, ...extra });
const context = (home, extra) => ({ hass: home.hass, layout: home.view().layout, ui: ui(extra), now: NOW, zone: ZONE, admin: true });
const editing = async (home, extra) => { const { layout, ...rest } = await home.callWS({ type: "house_lookout/edit" }); return { section: "rooms", room: null, control: null, picker: null, ...rest, draft: copy(layout), ...extra }; };

test("no entity text becomes markup on any page", async () => {
  const home = new FakeHome({ now: NOW });
  for (const [id, state] of Object.entries(home.states)) {
    const attributes = { ...state.attributes, friendly_name: NASTY };
    if (typeof attributes.unit_of_measurement === "string") attributes.unit_of_measurement = NASTY;
    if (attributes.entity_picture) attributes.entity_picture = `/x${NASTY}`;
    home.states[id] = { ...state, attributes, state: Number.isFinite(Number(state.state)) || ["on", "off", "heat"].includes(state.state) ? state.state : NASTY };
  }
  const spoil = (value) => { for (const key of Object.keys(value ?? {})) { if (key === "name" || key === "label") value[key] = NASTY; else if (typeof value[key] === "object") spoil(value[key]); } };
  spoil(home.layout);
  home.build();
  for (const tab of ["home", "rooms", "energy", "map"]) for (const room of home.layout.rooms) assert.ok(!pageView(context(home, { tab, room: room.id })).includes("<img src=x"), tab);
  home.layout.household = "clock";
  for (const person of home.layout.people) assert.ok(!pageView(context(home, { who: person.id })).includes("<img src=x"), "clock");
  for (const section of home.layout.sections) {
    for (const room of [null, ...home.layout.rooms.map((each) => each.id)]) {
      const editor = await editing(home, { section: section.key, room, control: home.layout.rooms.find((each) => each.id === room)?.controls[0]?.id, picker: { path: "slots/rate", query: NASTY } });
      assert.ok(!editView(context(home, { editor })).includes("<img src=x"), section.key);
    }
  }
});

test("every page draws with everything missing", () => {
  const home = new FakeHome({ now: NOW });
  home.states = {};
  home.build();
  for (const tab of ["home", "rooms", "energy", "map"]) assert.ok(!/undefined|NaN|\[object|null/.test(pageView(context(home, { tab }))), tab);
  const gone = new FakeHome({ now: NOW });
  for (const id of Object.keys(gone.states)) gone.states[id] = { ...gone.states[id], state: "unavailable", attributes: {} };
  gone.build();
  for (const tab of ["home", "rooms", "energy", "map"]) assert.ok(!/undefined|NaN|\[object|null/.test(pageView(context(gone, { tab }))), tab);
});

test("a picture that failed gives way to the next one, then to initials", () => {
  const home = new FakeHome({ now: NOW });
  const faces = (bad) => pageView(context(home, { badPictures: new Map(bad.map((url) => [url, NOW])) })).split("<img").length - 1;
  assert.equal(faces([]), FAMILY.filter((each) => each[6]).length);
  assert.equal(faces(["/preview/faces.svg#sam"]), FAMILY.filter((each) => each[6]).length - 1);
});

test("only administrators are offered Edit", () => {
  const home = new FakeHome({ now: NOW });
  assert.ok(pageView(context(home)).includes('data-do="edit"'));
  assert.ok(!pageView({ ...context(home), admin: false }).includes('data-do="edit"'));
});

test("nothing can be switched while Home Assistant is out of reach", () => {
  const home = new FakeHome({ now: NOW });
  const html = pageView(context(home, { tab: "rooms", room: "living_room", connected: false }));
  for (const [, attributes] of html.matchAll(/<(?:button|input)([^>]*(?:data-do="toggle"|data-slide|data-do="lights_off")[^>]*)>/g)) assert.match(attributes, /disabled/);
});

test("the draft can be reordered, added to and removed from", async () => {
  const home = new FakeHome({ now: NOW });
  const { draft, control_styles: styles, areas } = await editing(home);
  assert.ok(move(draft, "rooms/kitchen", -1));
  assert.ok(!move(draft, "rooms/kitchen", -1));
  assert.equal(draft.rooms[0].id, "kitchen");
  choose(draft, "rooms/kitchen/controls/+", "light.picture", styles);
  assert.deepEqual([draft.rooms[0].controls.at(-1).style, draft.rooms[0].controls.at(-1).light], ["toggle", true]);
  remove(draft, "rooms/living_room/controls/picture_light");
  assert.deepEqual(draft.removed, [{ id: null, entity_id: "light.picture" }]);
  choose(draft, "rooms/living_room/controls/ceiling_fan/ref", "switch.table", styles);
  assert.equal(draft.rooms[1].controls.find((each) => each.id === "ceiling_fan").style, "toggle");
  choose(draft, "slots/rate", "sensor.demand", styles);
  assert.equal(draft.slots.rate.entity_id, "sensor.demand");
  draft.rooms.push({ id: "new", name: "New room", area_id: null, controls: [], known: [] });
  linkArea(draft, "new", "living_room", areas, styles);
  assert.equal(draft.rooms.at(-1).name, "Living Room");
  assert.equal(draft.rooms.at(-1).controls.length, 0); // Its light is already in another room.
  assert.equal(unnamed(draft), null);
  draft.rooms[0].name = " ";
  assert.equal(unnamed(draft), "Give every room a name first.");
});

test("a missing entity is described and can be dropped", async () => {
  const home = new FakeHome({ now: NOW, missing: true });
  const editor = await editing(home);
  assert.equal(problemTitle(editor.problems[0]), "Bedside Light in Bedroom no longer exists");
  assert.ok(editView(context(home, { editor })).includes("Choose another"));
  dropProblem(editor.draft, editor.problems[0]);
  assert.ok(!editView(context(home, { editor })).includes("Choose another"));
});

test("the picker finds every word and skips hidden entities", () => {
  const home = new FakeHome({ now: NOW });
  assert.deepEqual(findEntities(home.hass, ["light"], "light CORNER").shown.map((each) => each.id), ["light.corner"]);
  home.hass.entities = { "light.corner": { hidden: true } };
  assert.equal(findEntities(home.hass, ["light"], "corner").shown.length, 0);
});

test("no long dashes in the wording, and no made-up figures in the product", async () => {
  const folder = new URL("../custom_components/house_lookout/", import.meta.url);
  for (const name of (await readdir(folder, { recursive: true })).filter((each) => /\.(js|json|py)$/.test(each))) assert.ok(!/\u2014/.test(await readFile(new URL(name, folder), "utf8")), name);
  for (const name of ["views.js", "panel.js", "logic.js"]) assert.ok(!/\bexample\b/i.test(await readFile(new URL(`frontend/${name}`, folder), "utf8")), name);
});

test("the limits for the electricity being used can be chosen, and have to be in order", async () => {
  const home = new FakeHome({ now: NOW });
  const editor = await editing(home, { section: "status" });
  editor.draft.limits = { high: 850, very_high: 2000 };
  const html = editView(context(home, { editor }));
  assert.match(html, /data-select="limits\/high"/);
  assert.match(html, /<option value="850" selected>850 W/);
  assert.match(html, /<option value="2000" selected>2 kW/);
  assert.equal(unnamed(editor.draft), null);
  editor.draft.limits.very_high = 850;
  assert.match(unnamed(editor.draft), /higher level/);
  editor.draft.slots.demand = null;
  assert.ok(!editView(context(home, { editor })).includes("\"limits/high"));
});

test("the Home page shades when heat is expected", () => {
  const home = new FakeHome({ now: NOW });
  assert.equal(pageView(context(home)).split('class="warmth edge"').length - 1, 2);
  for (const row of home.states["sensor.forecast"].attributes.forecast) delete row.heating_demand_percent;
  const html = pageView(context(home));
  assert.ok(!html.includes("warmth") && !html.includes("eating expected"));
});

test("everyone has a tile, in the chosen order, and only batteries worth knowing about show", () => {
  const family = FAMILY.map((each) => [...each]);
  family[0][7] = { driving: true, speed: 67.6 };
  family[3][4] = 12;
  const html = pageView(context(new FakeHome({ now: NOW, family })));
  const tiles = html.split('<ul class="people')[1].split("</ul>")[0].split("<li ").slice(1);
  assert.deepEqual(tiles.map((each) => each.match(/<div><b>([^<]*)/)[1]), FAMILY.map((each) => each[1]));
  assert.match(tiles[0], /class="drives"[\s\S]*42 mph/);
  assert.match(tiles[3], /<em class="low">12%/);
  assert.ok(!tiles[1].includes("<em") && /phone 55%/.test(tiles[1]), "the rest is there for whoever needs it");
  assert.match(tiles[6], /<em><svg/);
});

test("the parcel box can switch something, and only when that was chosen", async () => {
  const home = new FakeHome({ now: NOW });
  const parcel = (ui) => pageView(context(home, ui)).match(/<(button|div) class="stat[^>]*>(?:(?!<\/\1>)[\s\S])*Parcel box[\s\S]*?<\/\1>/)[0];
  assert.match(parcel(), /^<button[^>]*role="switch" aria-checked="true"[^>]*data-do="tap" data-value="parcel"/);
  assert.match(parcel({ pending: { "tap:parcel": { say: "Turning off…" } } }), /Turning off…/);
  home.states["input_boolean.parcel"] = { ...home.states["input_boolean.parcel"], state: "off" };
  home.build();
  assert.match(parcel(), /aria-checked="false"/);
  home.layout.slots.parcel_tap = null;
  assert.ok(!pageView(context(home)).includes('data-do="tap"'));
  assert.match(editView(context(home, { editor: await editing(home, { section: "status" }) })), /Tap the parcel box to turn this on or off/);
});

test("the family clock is a choice, and a tap shows where someone is", async () => {
  const home = new FakeHome({ now: NOW });
  assert.ok(!pageView(context(home)).includes('class="dial"'));
  home.layout.household = "clock";
  const html = pageView(context(home));
  assert.equal(html.split('data-do="person"').length - 1, FAMILY.length);
  assert.ok(!/class="hand [^"]*place/.test(html)); // The boxes of the other layout use that name.
  assert.match(html, /aria-label="Robin, Allotment since \d\d:\d\d, phone 80%. Show on the map"/);
  assert.match(html, /Tap a face to see them on the map/);
  assert.match(pageView(context(home, { tab: "map", map: "ready", spot: "robin" })), /<b>Robin<\/b><span>Allotment since \d\d:\d\d, phone 80%/);
  assert.match(editView(context(home, { editor: await editing(home, { section: "household" }) })), /<option value="clock" selected>Family clock/);
  for (const id of Object.keys(home.states)) home.states[id] = { ...home.states[id], state: "unavailable", attributes: {} };
  home.build();
  assert.ok(!/undefined|NaN|\[object|null/.test(pageView(context(home, { tab: "map", map: "ready", spot: "robin" }))));
});

test("a tile never takes on a style meant for something that floats over the page", () => {
  const family = FAMILY.map((each) => [...each]);
  const home = new FakeHome({ now: NOW, family });
  for (const id of Object.keys(home.states)) if (id.startsWith("device_tracker.") || id.startsWith("person.")) home.states[id] = { ...home.states[id], state: "unavailable", attributes: {} };
  home.build();
  const tiles = pageView(context(home)).split('<ul class="people')[1].split("</ul>")[0];
  const names = new Set([...tiles.matchAll(/class="([^"]*)"/g)].flatMap(([, each]) => each.split(" ")).filter(Boolean));
  assert.ok(names.has("unsure"));
  const floating = [...STYLE.matchAll(/(?:^|\})\s*\.([\w-]+)\{position:fixed/g)].map(([, name]) => name);
  assert.ok(floating.includes("lost"));
  assert.deepEqual(floating.filter((name) => names.has(name)), []);
});
