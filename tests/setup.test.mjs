// Setup: every control, nothing chosen in advance, and exactly what is sent. Run with: node --test tests/*.test.mjs
import assert from "node:assert/strict";
import test from "node:test";
import { SETUP_STYLE, areaUses, duration, setupActions, setupView, toSettings } from "../custom_components/house_lookout/frontend/setup.js";
import { candidates, tidy, unfinished, wayTo } from "../custom_components/house_lookout/frontend/setup-choices.js";
import { FakeSetup, blank, full, ref } from "../preview/fake-setup.js";

const NASTY = `"><img src=x onerror=alert(1)>`;
const plain = (value) => JSON.parse(JSON.stringify(value));
const UNESCAPE = { "&amp;": "&", "&lt;": "<", "&gt;": ">", "&quot;": '"', "&#39;": "'" };
const camel = (name) => name.replace(/-(\w)/g, (_, letter) => letter.toUpperCase());

/** A page with only what setup is promised, driven through its own markup. */
class Page {
  constructor(fake) { this.fake = fake; this._hass = fake.hass; this._ui = { setup: null }; this.said = []; }
  _draw() {}
  _say(text) { this.said.push(text); }
  get setup() { return this._ui.setup; }
  get html() { return setupView({ hass: this._hass, ui: this._ui, now: 0, zone: "Europe/London", admin: true }); }
  controls(tag = "button") {
    return [...this.html.matchAll(new RegExp(`<${tag}\\b[^>]*>`, "g"))].map(([markup]) => ({
      markup, disabled: / disabled/.test(markup),
      data: Object.fromEntries([...markup.matchAll(/data-([\w-]+)(?:="([^"]*)")?/g)].map(([, name, value]) => [camel(name), (value ?? "").replace(/&(amp|lt|gt|quot|#39);/g, (each) => UNESCAPE[each])])),
    }));
  }
  find(want) { return this.controls().find(({ data }) => Object.entries({ ...want, do: `setup-${want.do}` }).every(([key, value]) => data[key] === value)); }
  async press(action, want = {}, event) {
    const found = this.find({ do: action, ...want });
    assert.ok(found, `no button ${action} ${JSON.stringify(want)}`);
    assert.ok(!found.disabled, `${action} can't be pressed`);
    await setupActions[found.data.do].call(this, found.data, event);
  }
  set(path, value) { return this.press("set", { path, value: JSON.stringify(value) }); }
  async choose(path, value, want = {}) { await this.press("pick", { path, ...want }); await this.press("picked", { value }); }
  type(path, value) {
    const found = this.controls("input").find(({ data }) => data.setupText === path);
    assert.ok(found, `no box for ${path}`);
    setupActions.input.call(this, found.data, { target: { value } });
  }
  sent(type) { return this.fake.sent.filter((each) => each.type === `house_lookout/setup/${type}`); }
}
const open = async (options, step) => { const page = new Page(new FakeSetup(options)); await setupActions.open.call(page, { step }); await tick(); return page; };
const tick = () => new Promise((next) => setImmediate(next));
const codeForm = (...values) => { const inputs = values.map((value) => ({ value })); return { inputs, target: { closest: () => ({ querySelectorAll: () => inputs }) } }; };

/* ---------- Nothing chosen in advance ---------- */

test("a new home starts with nothing chosen, and opening every page chooses nothing", async () => {
  const page = await open({});
  for (const step of ["areas", "sound", "modes", "strict", "check"]) { await page.press("go", { step }); await tick(); if (page.find({ do: "more" })) await page.press("more"); assert.ok(page.html); }
  assert.deepEqual(tidy(page.setup.draft), blank());
  assert.equal(page.sent("save").length, 0);
});

test("a new area has only its times chosen, and lists only offer", async () => {
  const page = await open({});
  await page.press("new");
  assert.ok(!page.html.includes('aria-pressed="true"'), "that comes with the kind");
  assert.ok(!page.html.includes("What spots people?"), "questions wait for the kind of place");
  const [area] = page.setup.draft.areas;
  for (const kind of ["front", "private", "car", "way_in", "inside"]) {
    await page.set(`areas/${area.id}/kind`, kind);
    for (const { data } of page.controls().filter((each) => each.data.do === "setup-pick")) { await page.press("pick", { key: data.key }); assert.ok(page.html); await page.press("unpick"); }
    assert.deepEqual(plain(area), { id: area.id, name: "", kind, when: "both", people: [], movement: [], opens: [], cameras: [], lights: [], room_lights: [], location: [], times: null, hand_siren: false, sirens: [] });
  }
});

test("an area opened and left alone is forgotten", async () => {
  const page = await open({});
  await page.press("new");
  await page.press("go", { step: "sound" });
  assert.equal(page.setup.draft.areas.length, 0);
  await page.press("go", { step: "areas" });
  await page.press("new");
  await page.press("remove-area");
  assert.equal(page.setup.draft.areas.length, 0);
});

/* ---------- What is sent ---------- */

test("a flat with one camera and one phone", async () => {
  const page = await open({ only: ["binary_sensor.drive_camera_person", "camera.drive"] });
  await page.press("new");
  const path = `areas/${page.setup.area}`;
  page.type(`${path}/name`, "  Balcony ");
  await page.set(`${path}/kind`, "private");
  await page.choose(`${path}/people`, "binary_sensor.drive_camera_person");
  await page.choose(`${path}/cameras`, "camera.drive");
  await page.set(`${path}/when`, "both");
  await page.press("save-area");
  await page.press("next");
  await page.choose("night/phones", "phone1");
  await page.press("next");
  const id = page.setup.draft.areas[0].id;
  assert.equal(page.setup.step, "modes");
  assert.deepEqual(page.fake.settings, {
    ...blank(), night: { phones: ["phone1"], speakers: [] },
    areas: [{ id, name: "Balcony", kind: "private", when: "both", people: [ref("binary_sensor.drive_camera_person")], movement: [], opens: [], cameras: [ref("camera.drive")], lights: [], room_lights: [], location: [], times: null, hand_siren: false, sirens: [] }],
  });
  assert.ok(!page.html.includes("Car reminder"));
  await page.press("next");
  assert.ok(!page.html.includes("AI picture check"), "no AI service, no question");
});

test("a full home, built a tap at a time", async () => {
  const page = await open({});
  const add = async (name, kind, work) => {
    await page.press("new");
    const path = `areas/${page.setup.area}`;
    page.type(`${path}/name`, name);
    await page.set(`${path}/kind`, kind);
    await page.set(`${path}/when`, "both");
    await work(path);
    await page.press("save-area");
    assert.equal(page.setup.area, null, page.setup.problem);
    return page.setup.draft.areas.at(-1);
  };
  const empty = { when: "both", people: [], movement: [], opens: [], cameras: [], lights: [], room_lights: [], location: [], times: null, hand_siren: false, sirens: [] };
  const drive = await add("Driveway", "front", async (path) => {
    await page.choose(`${path}/people`, "binary_sensor.drive_camera_person");
    await page.choose(`${path}/movement`, "binary_sensor.drive_camera_motion");
    await page.choose(`${path}/cameras`, "camera.drive");
    await page.choose(`${path}/lights`, "light.floodlight");
    await page.set(`${path}/hand_siren`, true);
    await page.choose(`${path}/sirens`, "siren.drive_camera");
    await page.press("more");
    await page.set(`${path}/times`, "own");
    await page.press("step", { path: `${path}/times/first`, by: "1" });
  });
  const car = await add("Car", "car", async (path) => {
    await page.choose(`${path}/opens`, "lock.car");
    await page.choose(`${path}/opens`, "binary_sensor.car_boot");
    await page.choose(`${path}/location`, "device_tracker.car");
    await page.press("more");
    await page.choose(`${path}/people`, "binary_sensor.drive_camera_person");
  });
  const door = await add("Front door", "way_in", (path) => page.choose(`${path}/opens`, "binary_sensor.front_door"));
  const hall = await add("Hallway", "inside", async (path) => {
    await page.choose(`${path}/movement`, "binary_sensor.hall_motion");
    assert.ok(page.html.includes("Which lights can set off the camera?") && !page.html.includes("Which lights come on?"));
    await page.choose(`${path}/room_lights`, "light.porch");
  });

  await page.press("next");
  await page.choose("sirens", "siren.kitchen_camera");
  await page.choose("sirens", "media_player.bedroom");
  await page.press("step", { path: "sirens/1/volume", by: "-1" });
  await page.set("sirens/1/sound", "");
  page.type("sirens/1/sound", "media-source://pretend/loud.mp3");
  await page.press("step", { path: "siren_minutes", by: "1" });
  await page.choose("night/speakers", "assist_satellite.landing");
  assert.ok(!page.html.includes("Which voice?"));
  await page.choose("night/speakers", "media_player.bedroom");
  await page.choose("voice", "tts.home");
  await page.press("step", { path: "night/speakers/1/volume", by: "1" });
  await page.choose("night/phones", "phone1");
  await page.choose("away/phones", "phone1");
  await page.choose("away/phones", "phone2");
  await page.press("more");
  await page.choose("away/speakers", "notify.kitchen_speak");
  await page.choose("backup", "phone3");
  page.type("wording/lingering", " Someone is  by the house. ");
  page.type("wording/entry", "x");
  page.type("wording/entry", " ");
  await page.choose("scripts/break_in", "script.close_curtains");

  await page.press("next");
  await page.choose("people", "person.sam");
  await page.choose("people", "person.alex");
  const [sam, alex] = page.setup.draft.people;
  await page.choose(`people/${sam.id}/refs`, "device_tracker.sam_app");
  await page.choose(`people/${sam.id}/refs`, "device_tracker.sam_circle");
  page.type(`people/${alex.id}/name`, "Lex");
  await page.set("night_on/how", "time");
  page.type("night_on/from", "23:00");
  await page.set("away_on", "auto");
  await page.choose("upstairs", "binary_sensor.landing_motion");
  await page.press("step", { path: "entry_seconds", by: "1" });
  await page.press("more");
  await page.set("car_reminder", false);
  toSettings(page, "tablets");
  await page.choose("tablets", "user2");
  const [tablet] = page.setup.draft.tablets;
  await page.choose(`tablets/${tablet.id}/screen`, "switch.tablet_screen");
  await page.choose(`tablets/${tablet.id}/battery`, "sensor.tablet_battery");
  await page.choose(`tablets/${tablet.id}/wake`, "binary_sensor.landing_motion");
  await page.set(`tablets/${tablet.id}/screen_off`, 2);
  await page.choose(`tablets/${tablet.id}/charger`, "switch.tablet_charger");
  await page.press("step", { path: `tablets/${tablet.id}/charge_to`, by: "-1" });
  await page.choose("shows", "binary_sensor.doorbell_visitor");
  const [show] = page.setup.draft.shows;
  await page.choose(`shows/${show.id}/camera`, "camera.drive");
  page.type(`shows/${show.id}/name`, " Someone’s at the door ");
  await page.set("hide_sidebar", true);
  toSettings(page, "lookout");
  await page.press("go", { step: "modes" });

  await page.press("next");
  await page.set("preset", "strict");
  await page.press("step", { path: "first", by: "1" });
  await page.set("movers", true);
  await page.set("ai/on", true);
  await page.choose("ai/ref", "ai_task.pictures");
  await page.press("more");
  await page.press("step", { path: "practice/days", by: "-1" });
  await page.press("step", { path: "history_days", by: "1" });
  await page.press("next");
  await tick();
  assert.equal(page.setup.step, "check", page.setup.problem);
  const sound = page.fake.settings.sirens;
  assert.deepEqual(page.fake.settings, {
    areas: [
      { ...empty, id: drive.id, name: "Driveway", kind: "front", people: [ref("binary_sensor.drive_camera_person")], movement: [ref("binary_sensor.drive_camera_motion")], cameras: [ref("camera.drive")], lights: [ref("light.floodlight")], times: { first: 45, second: 120 }, hand_siren: true, sirens: [{ id: drive.sirens[0].id, ref: ref("siren.drive_camera"), volume: 80, sound: null }] },
      { ...empty, id: car.id, name: "Car", kind: "car", opens: [ref("lock.car"), ref("binary_sensor.car_boot")], location: [ref("device_tracker.car")], people: [ref("binary_sensor.drive_camera_person")] },
      { ...empty, id: door.id, name: "Front door", kind: "way_in", opens: [ref("binary_sensor.front_door")] },
      { ...empty, id: hall.id, name: "Hallway", kind: "inside", movement: [ref("binary_sensor.hall_motion")], room_lights: [ref("light.porch")] },
    ],
    sirens: [{ id: sound[0].id, ref: ref("siren.kitchen_camera"), volume: 80, sound: null }, { id: sound[1].id, ref: ref("media_player.bedroom"), volume: 70, sound: "media-source://pretend/loud.mp3" }],
    siren_minutes: 4,
    night: { phones: ["phone1"], speakers: [{ ref: ref("assist_satellite.landing"), volume: 40 }, { ref: ref("media_player.bedroom"), volume: 50 }] },
    away: { phones: ["phone1", "phone2"], speakers: [{ ref: ref("notify.kitchen_speak"), volume: 40 }] },
    backup: ["phone3"], voice: ref("tts.home"),
    people: [{ id: sam.id, name: "Sam", refs: [ref("person.sam"), ref("device_tracker.sam_app"), ref("device_tracker.sam_circle")] }, { id: alex.id, name: "Lex", refs: [ref("person.alex")] }],
    night_on: { how: "time", from: "23:00", to: "06:30", follow: null, follow_state: "on" }, away_on: "auto", upstairs: [ref("binary_sensor.landing_motion")],
    entry_seconds: 60, preset: "own", first: 30, second: 60, signs: 2, movers: true, practice: { on: true, days: 13, until: null }, ai: { on: true, ref: ref("ai_task.pictures") },
    tablets: [{ id: tablet.id, name: "Hall tablet", user_id: "user2", screen: ref("switch.tablet_screen"), battery: ref("sensor.tablet_battery"), wake: [ref("binary_sensor.landing_motion")], screen_off: 2, warn: 20, charger: ref("switch.tablet_charger"), charge_from: 20, charge_to: 80 }],
    shows: [{ id: show.id, name: "Someone’s at the door", when: ref("binary_sensor.doorbell_visitor"), camera: ref("camera.drive"), seconds: 30 }],
    tablet_return: 120, tablet_night: { how: "night", from: "22:30", to: "06:30" }, hide_sidebar: true, car_reminder: false, history_days: 15, wording: { lingering: "Someone is by the house." }, scripts: { break_in: ref("script.close_curtains") }, finished: false,
  });
  assert.ok(new Set([drive, car, door, hall].map((each) => each.id)).size === 4 && drive.id);
  await page.press("start");
  assert.equal(page.sent("finish").length, 1);
  assert.deepEqual(page.said.at(-1), "Practice has started.");
  assert.ok(page.find({ do: "close" }) && !page.find({ do: "start" }));
});

test("answers that no longer apply are cleared, not sent on quietly", () => {
  const settings = full();
  settings.areas[0].kind = "inside";
  settings.areas[0].times = { first: 15, second: 60 };
  settings.night.speakers = [];
  const sent = tidy(settings);
  assert.deepEqual([sent.areas[0].lights, sent.areas[0].sirens, sent.areas[0].hand_siren, sent.areas[0].times, sent.voice], [[], [], false, null, null]);
  assert.deepEqual(tidy(full()), full(), "a finished home is sent back unchanged");
});

/* ---------- Every control ---------- */

test("every control on every page works, and every page is sound markup", async () => {
  const starts = [["areas"], ["areas", "a1"], ["areas", "a2"], ["areas", "a3"], ["areas", "a5"], ["sound"], ["modes"], ["tablets"], ["strict"], ["check"]];
  let pressed = 0;
  const sound = (html, why) => {
    assert.ok(!/undefined|NaN|\[object/.test(html), `${why}: ${html.match(/.{60}(undefined|NaN|\[object).{30}/)?.[0]}`);
    for (const tag of ["div", "span", "button", "ul", "li", "label", "b", "p"]) assert.equal(html.split(new RegExp(`<${tag}[\\s>]`)).length, html.split(`</${tag}>`).length, `${why}: ${tag}`);
    for (const [, attributes, inside] of html.matchAll(/<button([^>]*)>(.*?)<\/button>/gs)) assert.ok(/aria-label="[^"]+"/.test(attributes) || inside.replace(/<[^>]+>/g, "").trim(), `${why}: a button with no name`);
  };
  for (const [step, area] of starts) {
    const ready = async () => {
      const page = await open({ settings: { ...full(), night_on: { how: "follow", from: "22:30", to: "06:30", follow: ref("input_select.house_mode"), follow_state: "Night" } }, codeSet: true }, step);
      if (area) await page.press("area", { value: area });
      if (page.find({ do: "more" })) await page.press("more");
      return page;
    };
    const first = await ready();
    sound(first.html, step);
    for (const { data, disabled } of first.controls()) {
      if (disabled) continue;
      const page = await ready();
      if (data.do === "settings") { page._do_edit = () => {}; toSettings(page, data.value); await tick(); if (page.setup) sound(page.html, data.value); continue; }
      assert.equal(typeof setupActions[data.do], "function", data.do);
      await setupActions[data.do].call(page, data, codeForm("", ""));
      await tick();
      sound(page.html, `${step} ${JSON.stringify(data)}`);
      pressed++;
    }
  }
  assert.ok(pressed > 200, String(pressed));
});

test("names from Home Assistant never become markup", async () => {
  const settings = full();
  const fake = new FakeSetup({ settings, codeSet: true, checks: [{ ok: false, name: NASTY, text: NASTY }] });
  for (const each of [...fake.options.entities, ...fake.options.phones, ...fake.options.users]) each.name = NASTY;
  for (const each of fake.options.entities) each.area = NASTY;
  for (const each of Object.values(fake.hass.states)) { each.attributes.options &&= [NASTY]; if (!["on", "off"].includes(each.state)) each.state = NASTY; }
  for (const list of [settings.areas, settings.people, settings.tablets]) for (const each of list) each.name = NASTY;
  settings.night_on = { how: "follow", from: NASTY, to: NASTY, follow: ref("input_select.house_mode"), follow_state: NASTY };
  settings.wording.entry = NASTY;
  settings.sirens[1].sound = NASTY;
  const page = new Page(fake);
  for (const step of ["areas", "sound", "modes", "tablets", "strict", "check"]) {
    await setupActions.open.call(page, { step });
    await tick();
    for (const area of step === "areas" ? [null, ...settings.areas.map((each) => each.id)] : [null]) {
      page.setup.area = area;
      page.setup.more = true;
      page.setup.problem = NASTY;
      const picks = page.controls().filter((each) => each.data.do === "setup-pick");
      for (const { data } of picks) { page.setup.picker = null; await page.press("pick", { key: data.key }); page.setup.picker.query = "img"; assert.ok(!page.html.includes("<img"), `${step} ${data.key}`); }
      assert.ok(!page.html.includes("<img"), step);
    }
  }
});

/* ---------- Lists ---------- */

test("lists offer sensible things, likely room first, told apart by room and state", async () => {
  const page = await open({ settings: full() });
  const list = (path, kind, extra) => candidates(page._hass, page.setup.options, page.setup.draft, { path, kind, ...extra });
  const movement = list("areas/a1/movement", "movement");
  assert.deepEqual(movement.near.map((each) => each.value), ["binary_sensor.drive_camera_motion"]);
  assert.ok(!movement.rest.some((each) => /vehicle|washer|person/.test(each.value)));
  const twins = movement.rest.filter((each) => each.name === "Motion").map((each) => each.about);
  assert.deepEqual(twins, ["Hallway · Clear now", "Kitchen · Movement now"]);
  assert.ok(list("areas/a1/movement", "movement", { all: true }).rest.some((each) => each.value === "binary_sensor.washer"));
  assert.ok(!list("areas/a1/people", "people").near.length, "already chosen things are left out");
  assert.deepEqual(list("areas/a5/movement", "movement", { query: "hall mot" }).rest.map((each) => each.value), ["binary_sensor.hall_motion"]);
  assert.deepEqual(list("sirens", "sirens").rest.map((each) => each.value).sort(), ["siren.drive_camera", "switch.old_alarm"]);
  assert.deepEqual(list("tablets/t1/screen", "screen", { path: "tablets/t1/screen" }).rest.map((each) => each.value), []);
  assert.ok(list("night/speakers", "speakers").rest.every((each) => !/tv|phone/.test(each.value)));
  assert.deepEqual(list("areas/a3/opens", "opens", { query: "lock" }).rest.concat(list("areas/a3/opens", "opens", { query: "lock" }).near).map((each) => each.about.split(" · ")[1]).sort(), ["Locked", "lock.car"].sort());
});

test("something chosen that has gone can be replaced or removed, and keeps its volume", async () => {
  const settings = full();
  settings.sirens[0].volume = 30;
  settings.sirens[0].ref = { id: null, entity_id: "siren.lost" };
  settings.night.phones = ["lost"];
  settings.areas[0].people = [{ id: null, entity_id: "binary_sensor.lost_person" }];
  const page = await open({ settings }, "sound");
  assert.match(page.html, /Not found in Home Assistant/);
  await page.choose("sirens", "siren.drive_camera", { at: "0" });
  assert.deepEqual(plain(page.setup.draft.sirens[0]), { id: "s2", ref: ref("siren.drive_camera"), volume: 30, sound: null });
  await page.choose("night/phones", "phone2", { at: "0" });
  assert.deepEqual(plain(page.setup.draft.night.phones), ["phone2"]);
  await page.press("go", { step: "areas" });
  assert.match(page.html, /Something you chose is missing/);
  await page.press("area", { value: "a1" });
  await page.press("drop", { path: "areas/a1/people/0" });
  assert.deepEqual(plain(page.setup.draft.areas[0].people), []);
});

/* ---------- Care ---------- */

test("one sign, and turning practice off, are confirmed first", async () => {
  for (const [path, want, read] of [["signs", 1, (draft) => draft.signs], ["practice/on", false, (draft) => draft.practice.on]]) {
    const page = await open({ settings: full() }, "strict");
    const before = read(page.setup.draft);
    await page.set(path, want);
    assert.equal(read(page.setup.draft), before);
    assert.match(page.html, /role="alert"/);
    await page.press("keep", { path });
    assert.equal(read(page.setup.draft), before);
    await page.set(path, want);
    await page.press("confirm", { path });
    assert.equal(read(page.setup.draft), want);
    await page.set(path, before);
    assert.equal(read(page.setup.draft), before, "going back needs no confirming");
  }
});

test("the second alert always comes after the first", async () => {
  const page = await open({ settings: full() }, "strict");
  await page.set("preset", "strict");
  for (let i = 0; i < 30; i++) { await page.press("step", { path: "first", by: "1" }); assert.ok(page.setup.draft.second > page.setup.draft.first); }
  for (let i = 0; i < 30; i++) { await page.press("step", { path: "second", by: "-1" }); assert.ok(page.setup.draft.second > page.setup.draft.first); }
  assert.equal(page.setup.draft.first, 300);
});

test("the code is typed twice, sent once, and kept nowhere", async () => {
  const page = await open({ settings: full() }, "modes");
  await page.press("code");
  await page.press("code-save", {}, codeForm("12", "12"));
  assert.match(page.html, /Use 4 to 8 numbers/);
  await page.press("code-save", {}, codeForm("7391", "7390"));
  assert.match(page.html, /don’t match/);
  assert.equal(page.sent("code").length, 0);
  const form = codeForm("7391", "7391");
  await page.press("code-save", {}, form);
  assert.deepEqual(page.sent("code"), [{ type: "house_lookout/setup/code", code: "7391" }]);
  assert.ok(form.inputs.every((input) => input.value === ""));
  assert.ok(!JSON.stringify(page._ui).includes("7391") && !page.html.includes("7391"));
  assert.match(page.html, /A code is set/);
});

test("pets, and downstairs at night with no sensor upstairs, are explained plainly", async () => {
  const settings = full();
  const strict = await open({ settings }, "strict");
  await strict.set("movers", true);
  assert.match(strict.html, /Movement alone never sounds a siren or wakes anyone\. Before a siren, a door has to open, or two devices that spot people have to agree\./);
  const warned = async (upstairs, change = {}) => {
    const page = await open({ settings: { ...full(), upstairs } }, "areas");
    await page.press("area", { value: "a4" });
    for (const [path, value] of Object.entries(change)) await page.set(`areas/a4/${path}`, value);
    return page.html.includes("Without a sensor upstairs, Lookout can’t tell you from a burglar at night. Movement here will only count after a door opens. You can add a sensor under Night and Away.");
  };
  assert.equal(await warned([]), true);
  assert.equal(await warned(settings.upstairs), false);
  assert.equal(await warned([], { when: "away" }), false);
  assert.equal(await warned([], { when: "night" }), true);
});

test("unsaved changes warn before leaving, and each step saves by itself", async () => {
  const page = await open({ settings: full() }, "strict");
  await page.set("movers", true);
  await page.press("close");
  assert.match(page.html, /changes that aren’t saved/);
  await page.press("stay");
  await page.press("save");
  assert.equal(page.fake.settings.movers, true);
  await page.press("close");
  assert.equal(page.setup, null);
  await setupActions.open.call(page, {});
  await page.press("go", { step: "strict" });
  await page.set("movers", false);
  await page.press("close");
  await page.press("leave");
  assert.equal(page.fake.settings.movers, true);
  assert.equal(page.setup, null);
});

test("someone else saving meanwhile is never overwritten", async () => {
  const page = await open({ settings: full() }, "strict");
  page.fake.revision = 9;
  await page.set("movers", true);
  await page.press("save");
  assert.match(page.html, /Someone else changed these settings/);
  assert.equal(page.fake.settings.movers, false);
  await page.press("reload");
  assert.equal(page.setup.step, "strict");
  await page.set("movers", true);
  await page.press("save");
  assert.equal(page.fake.settings.movers, true);
});

test("what is typed while saving is kept", async () => {
  const page = await open({ settings: full() }, "modes");
  page.type("people/p1/name", "Samuel");
  const saving = page.press("save");
  page.type("people/p1/name", "Samantha");
  await saving;
  assert.equal(page.setup.draft.people[0].name, "Samantha");
  assert.ok(page.find({ do: "save" }), "and still to be saved");
});

test("a save that can't work leads to the answer that's needed", async () => {
  const page = await open({ settings: full() }, "modes");
  await page.set("night_on/how", "follow");
  await page.press("next");
  assert.match(page.html, /Choose what turns Night on/);
  assert.equal(page.sent("save").length, 0);
  await page.choose("night_on/follow", "input_select.house_mode");
  assert.equal(unfinished(tidy(page.setup.draft)).field, "night_on");
  await page.set("night_on/follow_state", "Night");
  await page.press("next");
  assert.deepEqual(page.fake.settings.night_on, { how: "follow", from: "22:30", to: "06:30", follow: ref("input_select.house_mode"), follow_state: "Night" });
  page.fake.failing = { "house_lookout/setup/save": ["invalid", "Two areas have the same name."] };
  await page.set("movers", true);
  await page.press("save");
  assert.match(page.html, /Two areas have the same name/);
});

test("Check sends the draft, and leads straight to what's missing", async () => {
  const page = await open({ settings: full() }, "check");
  assert.deepEqual(page.sent("check")[0].settings, full());
  assert.match(page.html, /No code set/);
  assert.match(page.html, /Three things are worth knowing/);
  await page.press("fix", { value: "2" });
  assert.deepEqual([page.setup.step, page.setup.area, page._focus], ["areas", "a2", '[data-field="hand_siren"] :is(button,input)']);
  const to = (name, text) => { const way = wayTo({ name, text }, page.setup.draft); return way && [way.step, way.area ?? null, way.field]; };
  assert.deepEqual(to("Alex can’t be located"), ["modes", null, "people/p2"]);
  assert.deepEqual(to("No break-in siren", ""), ["sound", null, "sirens"]);
  assert.deepEqual(to("No phone for Away"), ["sound", null, "away_phones"]);
  assert.deepEqual(to("The front door has no sensor"), ["areas", "a3", "opens"]);
  assert.deepEqual(to("Something odd"), null);
});

test("tests save first, are sent once each, and say what happened", async () => {
  const page = await open({ settings: full() }, "sound");
  await page.press("step", { path: "sirens/0/volume", by: "-1" });
  await page.press("test", { what: "siren", id: "s2" });
  assert.equal(page.fake.settings.sirens[0].volume, 70);
  await page.press("test", { what: "speaker" });
  await page.press("test", { what: "phone", id: "phone1" });
  assert.deepEqual(page.sent("test").map(({ what, target }) => [what, target]), [["siren", "s2"], ["speaker", "media_player.bedroom"], ["phone", "phone1"]]);
  assert.match(page.html, /Played quietly/);
  await page.press("go", { step: "check" });
  await tick();
  await page.press("test", { what: "all" });
  assert.match(page.html, /What the test found/);
  assert.match(page.html, /It didn’t answer/);
});

test("hiding Home Assistant's sidebar is a choice, and says how to get it back", async () => {
  const page = await open({ settings: full() }, "tablets");
  assert.equal(page.setup.draft.hide_sidebar, false);
  assert.ok(!page.html.includes("still opens it"));
  await page.set("hide_sidebar", true);
  assert.ok(page.html.includes("Hidden while Lookout is open. The menu button at the top still opens it."));
  await page.press("save");
  assert.equal(page.sent("save").at(-1).settings.hide_sidebar, true);
});

test("when a wall tablet changes page by itself is a choice, once there is one", async () => {
  const none = await open({}, "tablets");
  assert.ok(!none.html.includes("Go back to the first page"));
  const page = await open({ settings: full() }, "tablets");
  assert.match(page.html, /At night it goes back to Lookout instead/);
  await page.set("tablet_return", 0);
  assert.match(page.html, /It stays on whichever page was opened/);
  await page.set("tablet_return", 30);
  assert.ok(!page.html.includes('data-setup-text="tablet_night/from"'));
  await page.set("tablet_night/how", "time");
  assert.match(page.html, /They don’t turn Night on/);
  for (const to of ["", "22:30"]) {
    page.type("tablet_night/to", to);
    assert.equal(unfinished(tidy(page.setup.draft)).field, "tablet_night");
  }
  page.type("tablet_night/to", "07:00");
  await page.press("save");
  const { settings } = page.sent("save").at(-1);
  assert.deepEqual([settings.tablet_return, settings.tablet_night], [30, { how: "time", from: "22:30", to: "07:00" }]);
});

test("a tablet signed in as an administrator is warned about", async () => {
  const settings = full();
  settings.tablets[0].user_id = "user1";
  const page = await open({ settings }, "tablets");
  assert.match(page.html, /won’t ask for the code/);
});

test("a charger needs a battery to go by, and room between starting and stopping", async () => {
  const page = await open({ settings: full() }, "tablets");
  assert.match(page.html, /<h1>Settings<\/h1>/);
  assert.ok(!page.html.includes("Start at"), "nothing to ask without a charger");
  await page.choose("tablets/t1/charger", "switch.tablet_charger");
  assert.match(page.html, /only told if it still falls to 15%/);
  const wrong = () => unfinished(tidy(page.setup.draft));
  assert.equal(wrong(), null);
  Object.assign(page.setup.draft.tablets[0], { charge_from: 80, charge_to: 85 });
  assert.match(wrong().text, /at least 10%/);
  Object.assign(page.setup.draft.tablets[0], { charge_from: 20, battery: null });
  assert.deepEqual([wrong().step, wrong().field], ["tablets", "tablets/t1"]);
});

test("a doorbell, a person or movement can bring up a camera", async () => {
  const page = await open({ settings: full() }, "tablets");
  const { near, rest } = candidates(page._hass, page.setup.options, page.setup.draft, { path: "shows", kind: "show_when" });
  const ids = [...near, ...rest].map((each) => each.value);
  for (const id of ["binary_sensor.doorbell_visitor", "binary_sensor.doorbell_person", "binary_sensor.garden_person", "binary_sensor.hall_motion"]) assert.ok(ids.includes(id), id);
  for (const id of ["binary_sensor.front_door", "binary_sensor.washer", "binary_sensor.drive_camera_vehicle", "input_boolean.bedtime"]) assert.ok(!ids.includes(id), id);
  await page.choose("shows", "binary_sensor.garden_person");
  assert.equal(page.setup.draft.shows.at(-1).name, "Garden person");
});

test("a doorbell needs a camera to show", async () => {
  const page = await open({ settings: full() }, "tablets");
  await page.choose("shows", "binary_sensor.doorbell_visitor");
  await page.press("save");
  assert.match(page.setup.problem, /which camera/);
  assert.equal(page.sent("save").length, 0);
  const [show] = page.setup.draft.shows;
  assert.equal(show.name, "Someone’s at the door");
  await page.press("drop", { path: `shows/${show.id}` });
  assert.deepEqual(page.setup.draft.shows, []);
});

test("wall tablets and Lookout share a draft, and the house pages ask about it first", async () => {
  const page = await open({ settings: full() }, "tablets");
  let house = 0;
  page._do_edit = () => { house += 1; };
  await page.set("hide_sidebar", true);
  toSettings(page, "lookout");
  assert.equal(page.setup.step, "areas");
  assert.equal(page.setup.draft.hide_sidebar, true);
  toSettings(page, "house");
  assert.equal(house, 0);
  assert.match(page.html, /You have changes that aren’t saved/);
  await page.press("save-close");
  assert.equal(page.fake.settings.hide_sidebar, true);
  assert.deepEqual([house, page.setup], [1, null]);
});

test("trouble opening says so and can be tried again", async () => {
  const fake = new FakeSetup();
  fake.failing = { "house_lookout/setup/get": ["not_allowed", "No"] };
  const page = new Page(fake);
  await setupActions.open.call(page, {});
  assert.match(page.html, /Only an administrator/);
  fake.failing = null;
  await page.press("reload");
  assert.match(page.html, /No areas yet/);
});

test("words and styles", () => {
  assert.deepEqual([15, 60, 90, 120].map(duration), ["15 seconds", "1 minute", "1 min 30 s", "2 minutes"]);
  assert.equal(areaUses(new FakeSetup().options, full().areas[1]), "2 door sensors, lock, tracker");
  for (const [, rule] of SETUP_STYLE.matchAll(/(?:^|\})([^{}@]+)\{/g)) for (const each of rule.replace(/\([^)]*\)/g, "").split(",")) assert.match(each.trim(), /^\.setup/, rule);
});
