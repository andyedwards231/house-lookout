// The Lookout page and alarm screens: what they show, what they never show, and the decisions behind them.
import assert from "node:assert/strict";
import test from "node:test";
import { inspect } from "node:util";
import { alarmKey, alarmStage, alarmView, announce, asideView, keypad, lasting, left, needsCode, purpose, tabletMove, visiting, visitorView } from "../custom_components/house_lookout/frontend/alarm.js";
import { Guard, Link } from "../custom_components/house_lookout/frontend/guard.js";
import { actions, alarmCamera, camerasOf, chosen, clockSeconds, dayStart, filtered, headline, kindOf, lookoutPage, mainCamera, modeSpans, range, sensorView, sirenArea, stayed, wantedCameras } from "../custom_components/house_lookout/frontend/lookout.js";
import { STYLE } from "../custom_components/house_lookout/frontend/style.js";
import { shownTabs } from "../custom_components/house_lookout/frontend/views.js";
import { FakeSecurity, SCENES, pastEvents, scene } from "../preview/fake-security.js";

const NOW = Date.UTC(2026, 11, 29, 2, 14, 50) / 1000;
const ZONE = "Europe/London";
const HOUR = 3600;

function guardOf(data, extra = {}) {
  const events = pastEvents(NOW);
  return { data, live: true, why: "gone", heard: NOW * 1000, aside: null, code: null, sure: null, holding: null, busy: null, done: null, camera: null, stills: new Map([["camera.driveway", { url: "/still.jpg", at: NOW * 1000 }]]), playing: null, picked: null, filter: "all", all: false, day: null, choosing: false, history: { events, at: 1, failed: false }, pictures: new Map(events.filter((e) => e.picture).map((e) => [e.id, e.picture])), test: null, ...extra };
}
function contextOf(name, { data = {}, guard = {}, home = new FakeSecurity({ name }), server = NOW, ...rest } = {}) {
  return { hass: home.hass, layout: home.layout(), ui: { tab: "lookout", menu: false, problems: 0 }, now: server * 1000, server, zone: ZONE, admin: false, shape: "", tab: "lookout", guard: guardOf(scene(name, NOW, data), guard), ...rest };
}
/** Every tag closed in the right order. */
function sound(html) {
  const open = [];
  for (const [, close, name, self] of html.matchAll(/<(\/?)([a-z][a-z0-9]*)\b(?:"[^"]*"|[^>"])*?(\/?)>/g)) {
    if (["img", "input", "br"].includes(name) || self) continue;
    if (close) assert.equal(open.pop(), name, html.slice(0, 200)); else open.push(name);
  }
  assert.deepEqual(open, []);
}

test("every scene draws sound markup, on a page, a wall tablet and a phone", () => {
  for (const name of SCENES) for (const data of [{}, { admin: true, needs_code: false }, { tablet: true }, { practice_until: NOW + 86400 }]) for (const live of [true, false]) for (const shape of ["", "phone"]) {
    const context = contextOf(name, { data, guard: { live, why: "lost" }, shape });
    for (const html of [lookoutPage(context), alarmView(context, ""), asideView(context)]) { sound(html); assert.ok(!/undefined|NaN|\[object/.test(html), `${name}: ${html.match(/.{60}(undefined|NaN|\[object).{20}/)?.[0]}`); }
  }
});

test("a page that has lost touch never says all is quiet", () => {
  for (const why of ["lost", "gone", "loading"]) for (const tablet of [true, false]) {
    const html = lookoutPage(contextOf("quiet", { data: { tablet }, guard: { live: false, why } }));
    assert.ok(!html.includes("All quiet") && !html.includes("Live now") && !html.includes(">Live<"), why);
    assert.ok(!html.includes("data-hold") && !html.includes("going outside"), "no buttons that can't work");
  }
  const never = contextOf("quiet", { guard: { data: null, live: false, why: "gone" } });
  assert.match(lookoutPage(never), /isn’t answering/);
});

test("names from Home Assistant never become markup", () => {
  const evil = '<img src=x onerror="alert(1)">';
  const swap = (value) => (typeof value === "string" && !/^(a\d|e[\d.]|i\d|camera\.|\/|quiet|seen|open|moving|locked|fault|front|private|car|way_in|inside|night|away|off|entry|warning|break_in|checking|lingering|urgent|watching|full|partly|mode|opened|moving_inside)/.test(value) ? evil : Array.isArray(value) ? value.map(swap) : value && typeof value === "object" ? Object.fromEntries(Object.entries(value).map(([k, v]) => [k, swap(v)])) : value);
  for (const name of SCENES) for (const tablet of [true, false]) {
    const context = contextOf(name, { data: { tablet } });
    context.guard.data = swap(context.guard.data);
    context.guard.history.events = swap(context.guard.history.events);
    context.guard.code = { count: 1, error: evil, busy: false };
    for (const html of [lookoutPage(context), alarmView(context, ""), asideView({ guard: { ...context.guard, aside: alarmKey(context.guard.data) } })]) assert.ok(!html.includes("<img src=x"), name);
  }
});

test("time left and time stayed read naturally", () => {
  assert.equal(lasting(1), "1 second");
  assert.equal(lasting(47.9), "47 seconds");
  assert.equal(lasting(120), "2 minutes");
  assert.equal(lasting(73), "1\u00a0min\u00a013\u00a0s");
  assert.equal(lasting(3 * HOUR + 60), "3 hours 1 min");
  assert.equal(left(NOW + 31.2, NOW), 32);
  assert.equal(left(NOW - 5, NOW), 0);
  assert.equal(clockSeconds(NOW * 1000, ZONE), "02:14:50");
});

test("the countdown comes from when it ends, by the server's time", () => {
  const show = (server) => alarmView(contextOf("entry", { server }), "").match(/<b>(\d+)<\/b>/)?.[1];
  assert.equal(show(NOW), "32");
  assert.equal(show(NOW + 10.5), "22");
  assert.match(alarmView(contextOf("entry", { server: NOW + 40 }), ""), /Time is up/);
});

test("the keypad says how many numbers, never which", () => {
  const data = scene("entry", NOW);
  const html = keypad(data, { count: 3 });
  assert.match(html, /3 numbers entered/);
  assert.match(html, /data-do="send_code" disabled/);
  assert.ok(!/data-do="send_code" disabled/.test(keypad(data, { count: 4 })));
  assert.match(keypad(data, { count: 0, error: "Wrong code. Try again" }), /class="wrong"/);
  assert.equal(purpose(data).press, "its_me");
  assert.equal(purpose(scene("break_in", NOW)).press, "stop");
  assert.deepEqual(purpose(data, { mode: "off" }), { mode: "off" });
});

test("someone who doesn't need the code confirms instead", () => {
  const context = contextOf("entry", { data: { needs_code: false } });
  assert.ok(!alarmView(context, "").includes("data-do=\"digit\""));
  assert.match(alarmView(context, ""), /data-do="sure" data-value="its_me"/);
  context.guard.sure = "its_me";
  assert.match(alarmView(context, ""), /data-do="press" data-value="its_me"/);
  assert.equal(needsCode({ needs_code: true, code_set: false }), false);
});

test("an alarm can be put aside, except on a wall tablet, and comes back when it changes", () => {
  assert.match(alarmView(contextOf("break_in"), ""), /data-do="aside"/);
  assert.ok(!alarmView(contextOf("break_in", { data: { tablet: true } }), "").includes("data-do=\"aside\""));
  const data = scene("entry", NOW);
  const guard = guardOf(data, { aside: alarmKey(data) });
  assert.equal(alarmStage(data, guard), null);
  assert.match(asideView({ guard }), /Front door opened/);
  assert.equal(alarmStage(scene("break_in", NOW), guard), "break_in");
});

test("a screen reader hears each stage once, without the seconds", () => {
  const first = announce(contextOf("entry"));
  assert.equal(first, announce(contextOf("entry", { server: NOW + 9 })));
  assert.equal(first, "Front door opened. Enter your code.");
  assert.equal(announce(contextOf("quiet")), "");
});

test("buttons fit what is happening", () => {
  const say = (name, extra) => { const context = contextOf(name, extra); return actions(context, mainCamera(camerasOf(context.guard.data, context.hass), context.guard.data, null)); };
  assert.match(say("lingering"), /It’s fine[\s\S]*Hold for siren/);
  assert.match(say("quiet"), /I’m going outside/);
  assert.ok(!/going outside|It’s fine/.test(say("hold")));
  assert.match(say("hold"), /data-do="press" data-value="alerts_on"[^>]*>Start alerts again<[\s\S]*Hold for siren/);
  assert.match(say("off"), /Turn on Night/);
  assert.match(say("siren"), /stop_hand_siren/);
  assert.equal(say("unfinished"), "");
  assert.match(say("unfinished", { data: { admin: true } }), /Set up Lookout/);
  assert.match(headline(contextOf("unfinished", { data: { admin: true } }))[0], /isn’t set up/);
});

test("sirens that are quiet can be sounded by hand, after a question", () => {
  const page = (name, extra) => { const context = contextOf(name, extra); return lookoutPage(context) + alarmView(context, ""); };
  for (const tablet of [true, false]) for (const name of ["inside", "timed_out"]) {
    assert.match(page(name, { data: { tablet } }), /data-do="sure" data-value="sound_again"[^>]*>Sound the sirens</);
    assert.ok(!page(name, { data: { tablet } }).includes('data-do="press" data-value="sound_again"'));
    assert.match(page(name, { data: { tablet }, guard: { sure: "sound_again" } }), /Sound the sirens\?[\s\S]*data-do="press" data-value="sound_again"/);
  }
  for (const name of ["break_in", "quiet", "urgent", "off"]) assert.ok(!/>Sound the sirens</.test(page(name)), name);
  const stopped = contextOf("stopped");
  assert.match(alarmView(stopped, ""), /No, sound the sirens/);
  stopped.guard.data.incident.can_sound = false;
  assert.ok(!/sound the sirens/i.test(alarmView(stopped, "") + lookoutPage(stopped)));
});

test("an alert about inside is ended by whoever it was, not by It’s fine", () => {
  assert.match(lookoutPage(contextOf("inside")), /data-do="was_me"/);
  assert.ok(!lookoutPage(contextOf("inside")).includes("It’s fine"));
  assert.match(lookoutPage(contextOf("inside", { guard: { sure: "its_me" } })), /data-do="press" data-value="its_me"/);
  const code = { press: "its_me", count: 0, error: null, busy: false };
  for (const tablet of [true, false]) assert.match(lookoutPage(contextOf("inside", { data: { tablet }, guard: { code } })), /Enter your code to end this alert/);
  assert.deepEqual(purpose(scene("inside", NOW), code), { press: "its_me" });
});

test("the test and the devices say what is known", () => {
  const says = (data, name = "quiet") => lookoutPage(contextOf(name, { data })).match(/class="about">([\s\S]*?)<\/div>/)[1].replace(/<[^>]*>/g, " ");
  assert.match(says({ tested_at: Date.UTC(2026, 4, 3, 12) / 1000 }), /Every device is answering +14 devices\. Last tested on Sunday 3 May\./);
  assert.match(says({ tested_at: null, devices: 1 }), /1 device\. Not tested yet/);
  assert.ok(!/answering/.test(says({ devices: 0, tested_at: null })));
  assert.match(says({ tested_at: null }, "problem"), /1 thing needs attention[\s\S]*Not tested yet/);
});

test("a code is gone from memory as soon as it is sent", async () => {
  const sent = [];
  let answer;
  const page = { _hass: { callWS: (message) => { sent.push(message.code); return new Promise((yes, no) => { answer = { yes, no }; }); } }, _draw() {}, _say() {} };
  const guard = new Guard(page, { within: (each) => each });
  guard.view.data = scene("break_in", NOW);
  const type = () => { for (const value of "2468") guard.do_digit({ value }); return guard.do_send_code(); };
  const kept = () => inspect({ ...guard, page: null }, { depth: 6 }).includes("2468");
  let sending = type();
  assert.ok(!kept());
  answer.yes({});
  await sending;
  assert.ok(!kept());
  sending = type();
  answer.no(Object.assign(new Error("No"), { code: "wrong_code" }));
  await sending;
  assert.ok(!kept());
  assert.deepEqual(sent, ["2468", "2468"]);
  assert.equal(guard.view.code.error, "Wrong code. Try again");
  // The server lets the person who stopped the sirens finish without the code, even if its message came first.
  const stopped = contextOf("stopped", { guard: { code: { count: 4, busy: true } } });
  assert.match(alarmView(stopped, ""), /Yes, turn Lookout off/);
  guard.close();
});

test("the siren button names its area when there is more than one", () => {
  const data = scene("siren", NOW, { sirens: null });
  const garden = camerasOf(data, { states: {} }).find((each) => each.area.name === "Garden");
  assert.equal(sirenArea(data, null).name, "Driveway");
  assert.equal(sirenArea(data, garden).name, "Garden");
  const context = contextOf("quiet", { guard: { data } });
  assert.match(actions(context, garden), /Hold for siren: Garden/);
  assert.equal(sirenArea({ areas: [] }, null), null);
});

test("the count goes on only while someone is still seen", () => {
  const data = scene("lingering", NOW);
  assert.equal(stayed(data, NOW + 5).count, 52);
  assert.match(stayed(data, NOW).next, /Urgent alert in 1\u00a0min\u00a013\u00a0s/);
  data.areas[0].state = "quiet";
  assert.equal(stayed(data, NOW + 5).count, 47);
  assert.equal(stayed(scene("urgent", NOW), NOW).next, null);
  assert.equal(stayed(scene("quiet", NOW), NOW), null);
});

test("cameras: the trouble first, a tap wins, and an alarm never shows somewhere else", () => {
  const data = scene("break_in", NOW);
  const cameras = camerasOf(data, { states: {} });
  assert.equal(cameras.length, 4);
  assert.equal(mainCamera(cameras, data, null).id, "camera.kitchen");
  assert.equal(mainCamera(cameras, data, "camera.garden").id, "camera.garden");
  assert.equal(alarmCamera(cameras, data).id, "camera.kitchen");
  const quiet = scene("quiet", NOW);
  assert.equal(alarmCamera(camerasOf(quiet, { states: {} }), quiet), null);
});

test("nothing is fetched or played unless it can be seen", () => {
  assert.deepEqual(wantedCameras(contextOf("quiet", { tab: "home" }), false), { stills: [], live: null });
  assert.deepEqual(wantedCameras(contextOf("quiet", { guard: { live: false } }), false), { stills: [], live: null });
  assert.deepEqual(wantedCameras(contextOf("entry", { tab: "home" }), true), { stills: [], live: null });
  assert.deepEqual(wantedCameras(contextOf("break_in", { tab: "home" }), true), { stills: ["camera.kitchen"], live: "camera.kitchen" });
  assert.equal(wantedCameras(contextOf("quiet"), false).stills.length, 4);
});

test("a still picture says when it was taken, and only a playing one says Live", () => {
  const context = contextOf("quiet", { data: { tablet: true } });
  assert.match(lookoutPage(context), /At 02:14:50/);
  context.guard.playing = "camera.driveway";
  assert.match(lookoutPage(context), /<b>Driveway<\/b> Live/);
});

test("movement from upstairs isn't marked as trouble", () => {
  const data = scene("quiet", NOW, { inside: "let_off" });
  const hall = { ...data.areas[4], state: "moving", text: "Movement" };
  assert.deepEqual(sensorView(hall, data, NOW * 1000, ZONE), { name: "Hallway", now: "Movement", last: "From upstairs, so OK", hot: false });
  assert.equal(sensorView(hall, { ...data, inside: "watching" }, NOW * 1000, ZONE).hot, true);
  assert.equal(sensorView({ ...hall, watched: false }, { ...data, inside: "watching" }, NOW * 1000, ZONE).hot, false);
});

test("the timeline: kinds, filters, window, modes and what shows first", () => {
  const { areas } = scene("quiet", NOW);
  const events = pastEvents(NOW);
  assert.equal(kindOf({ key: "seen", area: "a1" }, areas), "person");
  assert.equal(kindOf({ key: "seen", area: "a5" }, areas), "move");
  assert.equal(kindOf({ key: "opened", area: "a2" }, areas), "door");
  const mixed = [...events, { id: "f", at: NOW, key: "fault", area: null, text: "" }, { id: "b", at: NOW, key: "break_in", area: "a4", text: "" }];
  assert.deepEqual(filtered(mixed, "door", areas).map((each) => each.key), ["opened", "fault", "break_in"]);
  assert.ok(!filtered(events, "all", areas).some((each) => each.key === "mode"));
  const span = range(null, NOW * 1000, ZONE);
  assert.equal(span.to, Date.UTC(2026, 11, 29, 3));
  assert.equal(span.to - span.from, 12 * HOUR * 1000);
  const [night] = modeSpans(events, span, NOW * 1000, "night", true);
  assert.equal(night.mode, "night");
  assert.deepEqual(modeSpans([{ key: "mode", at: NOW - 7200, mode: "away", text: "Turned to something" }, { key: "mode", at: NOW - 3600, mode: "off", text: "" }], span, NOW * 1000, "off", true).map((each) => each.mode), ["away", "off"]);
  assert.ok(night.left > 0 && night.left + night.width < 100);
  assert.deepEqual(modeSpans([], span, NOW * 1000, "away", true).map((each) => each.mode), ["away"]);
  assert.equal(chosen(filtered(events, "all", areas), null).level, "lingering");
  assert.equal(chosen(events, "e2.3").id, "e2.3");
  assert.equal(chosen([], null), null);
});

test("a chosen day is a whole day, even when the clocks change", () => {
  const day = dayStart("2026-10-25", NOW * 1000, ZONE);
  const { from, to } = range(day, NOW * 1000, ZONE);
  assert.equal((to - from) / 3.6e6, 25);
  assert.equal(dayStart("2027-05-01", NOW * 1000, ZONE), null);
  assert.equal(dayStart("0002-01-01", NOW * 1000, ZONE), null);
  assert.equal(dayStart("", NOW * 1000, ZONE), null);
});

test("wall tablets move by themselves, gently, and nothing else does", () => {
  const at = (extra) => tabletMove({ tablet: true, night: true, go: null, home: "home", back: 120_000, tab: "rooms", down: false, idle: 0, busy: false, ...extra });
  assert.deepEqual(at({ tablet: false, go: "lookout", idle: 1e9 }), {});
  assert.deepEqual(at({ go: "lookout", idle: 6000 }), { tab: "lookout" });
  assert.deepEqual(at({ go: "lookout", idle: 1000 }), { wait: 4000 });
  assert.ok(at({ go: "lookout", idle: 6000, down: true }).wait > 0);
  assert.ok(at({ idle: 119_000 }).wait > 0);
  assert.deepEqual(at({ idle: 120_000 }), { tab: "lookout" });
  assert.ok(at({ idle: 120_000, busy: true }).wait > 0);
  assert.deepEqual(at({ tab: "lookout", idle: 1e6 }), {});
  assert.deepEqual(at({ night: false, tab: "home", idle: 1e6 }), {});
  assert.deepEqual(at({ night: false, go: "home", tab: "lookout", idle: 6000 }), { tab: "home" });
});

test("nothing in the zoomed page is sized in container units, which Safari zooms twice", () => {
  const clock = STYLE.slice(STYLE.indexOf(".dial-room{"), STYLE.indexOf("/* charts */"));
  assert.match(clock, /\.dial\{[^}]*width:var\(--dial,100%\)/);
  assert.doesNotMatch(clock, /\dcq|container-type/);
});

test("a wall tablet left on another page goes back to its main one after the chosen time", () => {
  const at = (extra) => tabletMove({ tablet: true, night: false, go: null, home: "home", back: 30_000, tab: "rooms", down: false, idle: 0, busy: false, ...extra });
  for (const tab of ["rooms", "energy", "map", "lookout"]) assert.deepEqual(at({ tab, idle: 30_000 }), { tab: "home" });
  assert.deepEqual(at({ idle: 10_000 }), { wait: 20_000 });
  assert.deepEqual(at({ night: true, idle: 30_000 }), { tab: "lookout" });
  assert.deepEqual(at({ home: "energy", idle: 30_000 }), { tab: "energy" });
  for (const held of [{ down: true }, { busy: true }]) assert.deepEqual(at({ ...held, idle: 1e6 }), { wait: 1000 });
  assert.deepEqual(at({ tablet: false, idle: 1e9 }), {});
  for (const night of [true, false]) assert.deepEqual(at({ back: 0, night, idle: 1e9 }), {}, "never means never");
  assert.deepEqual(at({ back: 0, night: true, go: "lookout", idle: 6000 }), { tab: "lookout" }, "night still changes the page once");
});

test("a tablet through a day and a night, by the clock", (t) => {
  let now = 1000;
  t.mock.method(performance, "now", () => now);
  t.mock.timers.enable({ apis: ["setTimeout"] });
  const pass = (seconds) => { for (let i = 0; i < seconds; i += 1) { now += 1000; t.mock.timers.tick(1000); } };
  const page = { _ui: { tab: "home" }, _layout: new FakeSecurity().layout(), _draw() {}, _do_tab({ value }) { this._ui.tab = value; guard.moved(); } };
  const guard = new Guard(page, {});
  const hear = (mode, tablet_night, more = {}) => guard._receive({ ...scene("off", NOW, { tablet: true }), mode, tablet_night, tablet_return: 30, ...more });
  const tap = (value) => { guard._touched = now; page._do_tab({ value }); };
  hear("off", false);
  tap("rooms");
  pass(20);
  tap("energy");
  pass(20);
  assert.equal(page._ui.tab, "energy", "a touch starts the time again");
  pass(12);
  assert.equal(page._ui.tab, "home");
  tap("rooms");
  page._ui.editor = {};
  pass(300);
  assert.equal(page._ui.tab, "rooms", "nothing is lost while editing");
  page._ui.editor = null;
  pass(3);
  assert.equal(page._ui.tab, "home");
  hear("off", true); // The chosen time came. Night itself is off.
  pass(2);
  assert.equal(page._ui.tab, "lookout");
  tap("rooms");
  pass(32);
  assert.equal(page._ui.tab, "lookout", "at night it goes back to Lookout");
  hear("night", true);
  hear("off", true); // Night was turned off early, and it is still night.
  pass(60);
  assert.equal(page._ui.tab, "lookout");
  hear("off", false);
  pass(2);
  assert.equal(page._ui.tab, "home", "morning");
  hear("off", false, { tablet_return: 0 });
  tap("map");
  pass(1000);
  assert.equal(page._ui.tab, "map");
  hear("off", false, { tablet: false, tablet_return: 15 });
  pass(1000);
  assert.equal(page._ui.tab, "map", "other screens are never moved");
  guard.close();
});

test("pages with nothing on them have no tab, and Lookout always does", () => {
  const names = (empty) => shownTabs({ layout: new FakeSecurity({ empty }).layout() }).map(([key]) => key);
  assert.deepEqual(names(true), ["lookout"]);
  assert.deepEqual(names(false), ["home", "rooms", "energy", "map", "lookout"]);
  assert.equal(shownTabs({ layout: null }).length, 5);
});

test("a subscription starts again after a failure, and ignores what comes late", async () => {
  const home = new FakeSecurity();
  const connection = home.link();
  const got = [];
  let lost = 0;
  const link = new Link("house_lookout/security/subscribe", { receive: (data) => got.push(data), lost: () => { lost += 1; } });
  await link.open(connection);
  await new Promise((next) => setTimeout(next, 5));
  assert.equal(got.length, 1);
  const late = home.listeners["house_lookout/security/subscribe"];
  connection.fire("ready");
  await new Promise((next) => setTimeout(next, 5));
  assert.deepEqual([got.length, lost, connection.count("ready")], [2, 1, 1]);
  late({ now: 1 });
  assert.equal(got.length, 2);
  link.close();
  assert.equal(connection.count("ready"), 0);
});

test("kept picture addresses don't change with every answer, and a bad one gets its newest", () => {
  const guard = new Guard({ _hass: {}, _draw() {} }, {});
  const event = (sign) => ({ id: "e1", at: 1, picture: `/api/house_lookout/picture/e1?authSig=${sign}` });
  guard._events([event("a")]);
  guard._events([event("b")]);
  assert.match(guard.view.pictures.get("e1"), /=a$/);
  guard._signed -= 46 * 60_000; // Before they run out.
  guard._events([event("c")]);
  assert.match(guard.view.pictures.get("e1"), /=c$/);
  guard._events([event("b")]);
  assert.match(guard.view.pictures.get("e1"), /=c$/);
  guard.badPicture("e1");
  assert.match(guard.view.pictures.get("e1"), /=b$/);
  guard.badPicture("e1");
  assert.equal(guard.view.pictures.has("e1"), false);
  guard._events([]);
  assert.equal(guard.view.pictures.size, 0);
});

test("the colours are easy to read", () => {
  const light = (hex) => { const [r, g, b] = [1, 3, 5].map((i) => parseInt(hex.slice(i, i + 2), 16) / 255).map((c) => (c <= 0.03928 ? c / 12.92 : ((c + 0.055) / 1.055) ** 2.4)); return 0.2126 * r + 0.7152 * g + 0.0722 * b; };
  const contrast = (a, b) => { const [x, y] = [light(a), light(b)].sort((m, n) => n - m); return (x + 0.05) / (y + 0.05); };
  for (const [front, back] of [
    ["#ffffff", "#00796B"], ["#0C1211", "#4DB6A9"], ["#B93C0A", "#EEF2F1"], ["#B93C0A", "#E3EAE8"], ["#F0834A", "#0C1211"], ["#F0834A", "#26322F"], ["#4A5956", "#E3EAE8"], ["#A9B8B4", "#26322F"], ["#A9B8B4", "#17201E"],
    ["#ffffff", "#A32A08"], ["#3D2600", "#FFD27D"], ["#7A4B00", "#FFF1D6"], ["#F3C777", "#3A2E17"], ["#4A5956", "#C9D4D1"], ["#A9B8B4", "#3A4845"], ["#7E1F04", "#ffffff"],
  ]) assert.ok(contrast(front, back) >= 4.5, `${front} on ${back}: ${contrast(front, back).toFixed(2)}`);
});

test("sound words and styles", () => {
  assert.equal(STYLE.split("{").length, STYLE.split("}").length);
  for (const name of SCENES) {
    const context = contextOf(name, { data: { admin: true }, guard: { test: { stage: "ask" } } });
    const words = (lookoutPage(context) + alarmView(context, "")).replace(/<[^>]*>/g, " ");
    assert.ok(!/\w'\w|—/.test(words), name);
  }
});

test("a doorbell's camera comes up, can be closed, and never covers an alarm or stale news", () => {
  const showing = { id: "1-1", camera: "camera.porch", title: "<b>Door</b>", until: 99 };
  const guard = { live: true, shut: null, data: { showing } };
  assert.equal(visiting({ guard }), showing);
  assert.equal(visiting({ guard: { ...guard, shut: "1-1" } }), null);
  assert.equal(visiting({ guard: { ...guard, shut: "1-0" } }), showing, "the next ring comes up again");
  assert.equal(visiting({ guard: { ...guard, live: false } }), null);
  assert.equal(visiting({ guard: { ...guard, data: { showing: null } } }), null);
  const html = visitorView(showing, "");
  assert.ok(!html.includes("<b>Door") && /data-do="shut" data-value="1-1"/.test(html));
  assert.deepEqual(wantedCameras({ guard, hass: {}, tab: "home" }, "visitor"), { stills: ["camera.porch"], live: "camera.porch" });
});
