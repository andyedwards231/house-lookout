// House Lookout: the Lookout page as markup, and what it works out from Home Assistant. Everything from Home Assistant goes through esc().
import { DAY, HOUR, MINUTE, clock, esc, longDate, moment, nameOf, offline, startOfDay, stateOf, zoned } from "./logic.js";
import { alarming, boxed, keypad, lasting, left, modeName, soundSirens } from "./alarm.js";
import { top } from "./views.js";

const sentence = (value) => { const word = String(value ?? ""); return word.charAt(0).toUpperCase() + word.slice(1); };
export function clockSeconds(time, zone) {
  return clock(time, zone).replace(/\d+\D\d+/, (at) => `${at}:${String(zoned(time, zone).second).padStart(2, "0")}`);
}

/* ---------- Cameras ---------- */

/** Every chosen camera once, with the area it belongs to. */
export function camerasOf(data, hass) {
  const seen = new Set();
  return (data?.areas ?? []).flatMap((area) => (area.cameras ?? []).filter((id) => !seen.has(id) && seen.add(id))
    .map((id, i) => ({ id, area, name: i ? nameOf(hass, id) : area.name })));
}

/** An urgent alert about a door or movement inside. "It's fine" is only for people outside. */
const insideAlert = (data) => data.level === "urgent" && data.incident?.count == null && ["inside", "way_in"].includes(data.areas.find((area) => area.id === data.incident?.area)?.kind);

/** The one shown large: what was tapped, then where the trouble is, then the first. */
export function mainCamera(cameras, data, picked) {
  return cameras.find((each) => each.id === picked) ?? cameras.find((each) => each.area.id === data?.incident?.area)
    ?? (data && insideAlert(data) ? cameras.find((each) => each.area.kind === "inside") : null) ?? cameras[0] ?? null;
}

/** During an alarm, the camera that shows it, or nothing. A picture of somewhere else would mislead. */
export function alarmCamera(cameras, data) {
  return cameras.find((each) => each.area.id === data.incident?.area)
    ?? cameras.find((each) => each.area.kind === "inside" && ["seen", "moving"].includes(each.area.state)) ?? null;
}

function missing(camera, { hass, guard, zone }) {
  const state = stateOf(hass, camera.id);
  const still = guard.stills.get(camera.id);
  if (guard.live && !still?.gone && !offline(state)) return still?.url ? null : "Loading";
  const since = still?.at ?? (offline(state) ? Date.parse(state?.last_changed) : NaN);
  return since > 0 ? `No picture since ${clock(since, zone)}` : "No picture";
}

/** The large camera: a still underneath, and Home Assistant's own live picture on top once it plays. */
export function bigPicture(camera, context, words) {
  const { guard, zone } = context;
  const still = guard.stills.get(camera.id);
  const none = missing(camera, context);
  const live = guard.live && guard.playing === camera.id;
  return `<div class="shot"><div class="still">${none ? `<span class="gone">${none}</span>` : `<img src="${esc(still.url)}" alt="${esc(`Latest picture: ${camera.name}`)}">`}</div>
    <div class="stream ${live ? "on" : ""}" data-keep="live" inert></div><span class="tag"><b>${esc(camera.name)}</b> ${esc(words ?? (live ? "Live" : none ? "" : `At ${clockSeconds(still.at, zone)}`))}</span></div>`;
}

function smallPictures(cameras, context) {
  return `<div class="side ${cameras.length > 3 ? "many" : ""}">${cameras.map((each) => {
    const none = missing(each, context);
    return `<button type="button" class="thumb" data-do="camera" data-value="${esc(each.id)}" aria-label="${esc(`Show ${each.name} larger${none ? `. ${none}` : ""}`)}">${none ? `<span class="gone">${none === "Loading" ? none : "No picture"}</span>` : `<img src="${esc(context.guard.stills.get(each.id).url)}" alt="">`}<span class="tag">${esc(each.name)}</span></button>`;
  }).join("")}</div>`;
}

/* ---------- Headline and buttons ---------- */

const on = (data) => data.mode !== "off";
const waiting = { lost: "Lost touch with Home Assistant", gone: "Lookout isn’t answering", loading: "Checking the house…" };

export function headline({ guard, server, zone }) {
  const { data, live } = guard;
  if (!live) {
    const last = guard.heard ? ` Last heard from at ${clock(guard.heard, zone)}.` : "";
    return [waiting[guard.why], guard.why === "loading" ? "" : `This page can’t tell what is happening at home.${last}`];
  }
  if (!data.finished) return ["Lookout isn’t set up yet", data.admin ? "Choose what it watches and who it tells. Nothing is being watched until then." : "Nothing is being watched. Ask whoever looks after Home Assistant to set it up."];
  if (data.sirens?.area) return [data.headline, `The siren stops by itself in ${lasting(left(data.sirens.until, server))}.`];
  if (data.sirens) return [data.headline, `Sirens are sounding, and will stop in ${lasting(left(data.sirens.until, server))}.`];
  return [data.headline, data.detail];
}

/** Which area the siren button is for: the trouble, then the camera being looked at, then the first that has one. */
export function sirenArea(data, camera) {
  const able = (data?.areas ?? []).filter((area) => area.hand_siren);
  return able.find((area) => area.id === data.incident?.area) ?? able.find((area) => area.id === camera?.area.id) ?? able[0] ?? null;
}

function sirenButton(data, guard, camera) {
  const area = sirenArea(data, camera);
  if (!area) return "";
  const several = data.areas.filter((each) => each.hand_siren).length > 1;
  const name = several ? `Hold for siren: ${area.name}` : "Hold for siren";
  if (guard.sure === "siren") return `<span class="ask-siren" role="group" aria-label="Siren"><b>${esc(`Sound the ${area.name} siren?`)}</b><button type="button" class="btn hot" data-do="siren" data-value="${esc(area.id)}">Yes, sound it</button><button type="button" class="btn plain" data-do="unsure">No</button></span>`;
  const holding = guard.holding === area.id;
  return `<button type="button" class="btn hot hold ${holding ? "holding" : ""}" data-hold="${esc(area.id)}"><i aria-hidden="true"></i><span>${holding ? "Keep holding…" : esc(name)}</span></button>`;
}

export function actions(context, camera) {
  const { guard, server } = context;
  const { data } = guard;
  const button = (name, what, value = "", tone = "solid") => `<button type="button" class="btn ${tone}" data-do="${what}" data-value="${value}" ${guard.busy ? "disabled" : ""}>${name}</button>`;
  if (!guard.live) return "";
  if (!data.finished) return data.admin ? button("Set up Lookout", "setup") : "";
  if (data.sirens?.area) return button("Stop the siren", "press", "stop_hand_siren", "loud");
  if (alarming(data)) return `${button(data.sirens ? "Stop the sirens" : "Open the alarm screen", "recall", "", data.sirens ? "white" : "solid")}${soundSirens(data, guard)}`;
  if (insideAlert(data)) {
    if (guard.sure === "its_me") return `<span class="ask-siren" role="group" aria-label="It was me"><b>Was it you or your family?</b>${button("Yes, it was us", "press", "its_me")}${button("No", "unsure", "", "plain")}</span>`;
    if (guard.sure === "sound_again") return soundSirens(data, guard);
    return `${button("It was me", "was_me")}${soundSirens(data, guard)}`;
  }
  const siren = sirenButton(data, guard, camera);
  if (!on(data)) return `${button("Turn on Night", "mode", "night")}${siren}`;
  if (data.hold_until > server) return `${button("Start alerts again", "press", "alerts_on")}${siren}`;
  if (["seen", "lingering", "urgent"].includes(data.level)) return `${button("It’s fine", "press", "fine")}${siren}`;
  // With Away on, nobody is in to go out.
  return `${data.mode === "night" ? button("I’m going outside", "press", "going_out") : ""}${siren}`;
}

function notes({ guard, server, zone }) {
  const { data, live } = guard;
  if (!live || !data.finished) return "";
  const lines = [];
  if (on(data) && data.hold_until > server) lines.push(`Outside alerts are held until ${clock(data.hold_until * 1000, zone)}.`);
  if (data.practice_until > server) lines.push(`Practising until ${longDate(data.practice_until * 1000, zone)}. A break-in won’t sound the sirens yet.`);
  return lines.map((line) => `<p class="note">${line}</p>`).join("");
}

/* ---------- How long someone has stayed ---------- */

/** The count carries on between messages only while someone is still seen. */
export function stayed(data, server) {
  const { incident } = data ?? {};
  if (!incident?.second || !["seen", "lingering", "urgent"].includes(data.level)) return null;
  const seen = data.areas.find((area) => area.id === incident.area)?.state === "seen";
  const count = Math.max(0, (incident.count ?? 0) + (seen ? server - data.now : 0));
  const next = count < incident.first ? ["Alert", incident.first] : count < incident.second ? ["Urgent alert", incident.second] : null;
  return { count, seen, next: next && `${next[0]} in ${lasting(Math.ceil(next[1] - Math.floor(count)))}`, share: Math.min(1, count / incident.second), mark: incident.first / incident.second };
}

function ladder({ guard, server, zone }, short) {
  const { data } = guard;
  const stay = guard.live ? stayed(data, server) : null;
  if (!stay) return "";
  const { times = [], first, second } = data.incident;
  const steps = [...times.slice(-2).map((each) => [clockSeconds(each.at * 1000, zone), each.text]),
    ...(stay.count < first ? [[`At ${lasting(first)}`, "First alert"]] : []), ...(stay.count < second ? [[`At ${lasting(second)}`, "Urgent alert, lights flash"]] : [])].slice(0, 3);
  return `<div class="ladder"><div class="says"><span>There for ${lasting(stay.count)}</span><span class="due">${!stay.next ? "Urgent alert sent" : stay.seen ? stay.next : "Out of sight, count paused"}</span></div>
    <div class="rail" aria-hidden="true"><i style="width:${(stay.share * 100).toFixed(1)}%"></i><u style="left:${(stay.mark * 100).toFixed(2)}%"></u></div>
    <div class="steps">${steps.map(([at, text]) => `<span>${short ? "" : `<b>${at}</b>`}${esc(text)}</span>`).join("")}</div></div>`;
}

/* ---------- Doors, movement and the car ---------- */

const SENSORS = ["way_in", "inside", "car"];
export function sensorsOf(data) {
  return (data?.areas ?? []).filter((area) => SENSORS.includes(area.kind) || !area.cameras?.length);
}

export function sensorView(area, data, now, zone) {
  const busy = ["open", "moving", "seen", "unlocked", "fault"].includes(area.state);
  const upstairs = area.kind === "inside" && data.mode === "night" && data.inside === "let_off" && area.state === "moving";
  const at = area.at ? area.at * 1000 : null;
  const last = upstairs ? "From upstairs, so OK" : ["moving", "seen"].includes(area.state) ? "Now"
    : at ? `Since ${at < startOfDay(now, zone) ? `${longDate(at, zone).split(" ")[0]} ` : ""}${clock(at, zone)}` : "";
  return { name: area.name, now: area.text, last, hot: area.state === "fault" || (busy && area.watched && !upstairs && (area.kind !== "inside" || data.inside === "watching")) };
}

function tiles({ guard, now, zone }, extra = "") {
  const list = sensorsOf(guard.data);
  if (!list.length && !extra) return "";
  return `<div class="sensors" data-many="${list.length > 4}">${extra}${list.map((area) => {
    const view = sensorView(area, guard.data, now, zone);
    return `<div class="sensor ${view.hot && guard.live ? "hot" : ""}"><span>${esc(view.name)}</span><b>${esc(view.now)}</b><span>${guard.live ? esc(view.last) : "When last heard"}</span></div>`;
  }).join("")}</div>`;
}

/* ---------- The last 12 hours ---------- */

const FAULTS = ["fault", "fault_over", "restarted", "restarted_during", "low_battery", "lost_track", "code_lost"];
const DOORS = ["entry", "went_out", "welcome", "door_no_code", "keeps_opening", "stands_open", "left_open", "opened", "car_opened", "car_unlocked"];
const ALERTS = ["break_in", "warning", "would_sirens", "sirens_timed_out", "hand_siren", "stop"];
export function kindOf(event, areas = []) {
  if (event.key === "mode") return "mode";
  if (FAULTS.includes(event.key)) return "fault";
  if (ALERTS.includes(event.key)) return "alert";
  if (DOORS.includes(event.key)) return "door";
  if (["moving_inside", "one_sign"].includes(event.key) || areas.find((area) => area.id === event.area)?.kind === "inside") return "move";
  return "person";
}
/** Faults and alarms show under every filter, so choosing one never hides trouble. */
export const filtered = (events, filter, areas) => events.filter((each) => {
  const kind = kindOf(each, areas);
  return kind !== "mode" && (filter === "all" || kind === filter || kind === "fault" || kind === "alert");
});

/** What the timeline covers, in milliseconds: 12 hours on whole hours, or one day. */
export function range(day, now, zone) {
  if (day) return { from: day, to: startOfDay(day + 26 * HOUR, zone), step: 6 };
  const { minute, second } = zoned(now, zone);
  const to = Math.floor(now / 1000) * 1000 + (60 - minute) * MINUTE - second * 1000;
  return { from: to - 12 * HOUR, to, step: 3 };
}

/** The mode along the timeline. What it was before the first change isn't known, so that part stays blank. */
export function modeSpans(events, { from, to }, now, mode, today) {
  const changes = events.filter((each) => each.key === "mode" && each.at * 1000 < to).sort((a, b) => a.at - b.at);
  const end = Math.min(now, to);
  const place = (time) => ((Math.max(from, time) - from) / (to - from)) * 100;
  if (!changes.length) return today ? [{ mode, left: 0, width: place(end) }] : [];
  return changes.map((each, i) => {
    const start = place(each.at * 1000);
    return { mode: !changes[i + 1] && today ? mode : each.mode ?? null, left: start, width: Math.max(0, place(changes[i + 1] ? changes[i + 1].at * 1000 : end) - start) };
  });
}

const RANK = ["quiet", "seen", "lingering", "urgent", "entry", "warning", "break_in", "checking"];
/** What to show first: the worst thing, then the latest one with a picture. */
export function chosen(shown, picked) {
  const found = shown.find((each) => each.id === picked);
  if (found || !shown.length) return found ?? null;
  const worst = Math.max(...shown.map((each) => RANK.indexOf(each.level)));
  return (worst > 1 ? shown.findLast((each) => RANK.indexOf(each.level) === worst) : shown.findLast((each) => each.picture)) ?? shown.at(-1);
}

const dot = (kind) => `<i class="ink ${kind}" aria-hidden="true"></i>`;
const pictureOf = (event, guard) => guard.pictures.get(event.id) ?? null;
const about = (event) => [event.practice ? "Practice" : "", event.why?.length && event.why.at(-1).text !== event.text ? event.why.at(-1).text : ""].filter(Boolean).join(". ");

function timeline(context) {
  const { guard, hass, zone } = context;
  const { data, history } = guard;
  const now = context.server * 1000;
  const span = range(guard.day, now, zone);
  const events = history.events.filter((each) => each.at * 1000 >= span.from && each.at * 1000 < span.to);
  const shown = filtered(events, guard.filter, data.areas);
  const current = chosen(shown, guard.picked);
  const place = (time) => (((time - span.from) / (span.to - span.from)) * 100).toFixed(2);
  const today = !guard.day || now < span.to;
  const mark = (each) => {
    const pressed = each === current;
    return `<button type="button" class="mark ${pressed ? "sel" : ""}" style="left:${place(each.at * 1000)}%" data-do="event" data-value="${esc(each.id)}" aria-pressed="${pressed}" aria-label="${esc(`${clock(each.at * 1000, zone)} ${each.text}`)}">${dot(kindOf(each, data.areas))}</button>`;
  };
  const known = new Set(data.areas.map((area) => area.id));
  const loose = shown.filter((each) => !known.has(each.area));
  const lanes = [...data.areas.map((area) => ({ name: area.name, events: shown.filter((each) => each.area === area.id), gap: today && area.state === "fault" && area.at ? Math.max(span.from, area.at * 1000) : null })),
    ...(loose.length ? [{ name: "House", events: loose, gap: null }] : [])];
  const filters = [["all", "Everything"], ["person", "People"], ["door", "Doors"], ["move", "Movement"]];
  const hours = Array.from({ length: (guard.day ? 24 : 12) / span.step + 1 }, (_, i) => clock(span.from + i * span.step * HOUR, zone));
  const rows = [...shown].reverse();
  const at = shown.indexOf(current);
  const shownRows = guard.all ? rows : rows.slice(0, 6);
  const past = !current ? `<p class="q nothing">${history.failed ? "The history couldn’t be loaded. It will try again in a minute." : history.at ? "Nothing to show here." : "Loading…"}</p>` : `<div class="past"><div class="view">${pictureOf(current, guard) ? `<img src="${esc(pictureOf(current, guard))}" data-picture="${esc(current.id)}" alt="${esc(`Saved picture: ${current.text}`)}">` : ""}
      <div class="what-row"><div><h3>${esc(current.text)}</h3><p class="q">${clock(current.at * 1000, zone)}${current.end > current.at ? `, ${lasting(current.end - current.at)}` : ""}${current.practice ? ", practice" : ""}</p></div>
      <div class="hops"><button type="button" class="hop" data-do="event" data-value="${esc(shown[at - 1]?.id ?? "")}" aria-label="Earlier" ${at > 0 ? "" : "disabled"}><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M15 5l-7 7 7 7"/></svg></button><button type="button" class="hop" data-do="event" data-value="${esc(shown[at + 1]?.id ?? "")}" aria-label="Later" ${at < shown.length - 1 ? "" : "disabled"}><svg class="i" viewBox="0 0 24 24" aria-hidden="true"><path d="M9 5l7 7-7 7"/></svg></button></div></div>
      <ol>${(current.why ?? []).map((step) => `<li><b>${clockSeconds(step.at * 1000, zone)}</b><span>${esc(step.text)}</span></li>`).join("")}</ol></div>
    <ul class="rows">${shownRows.map((each) => `<li><button type="button" class="event ${each === current ? "sel" : ""}" aria-pressed="${each === current}" data-do="event" data-show="1" data-value="${esc(each.id)}"><span class="mini">${pictureOf(each, guard) ? `<img src="${esc(pictureOf(each, guard))}" data-picture="${esc(each.id)}" alt="" loading="lazy">` : dot(kindOf(each, data.areas))}</span><span class="text"><b>${esc(each.text)}</b><span>${esc(about(each))}</span></span><b class="at">${clock(each.at * 1000, zone)}</b></button></li>`).join("")}</ul></div>`;
  return `<section class="block history"><div class="head"><h2>${guard.day ? longDate(guard.day, zone) : "Last 12 hours"}</h2>
    <div class="filters" role="group" aria-label="Show">${filters.map(([key, name]) => `<button type="button" data-do="filter" data-value="${key}" aria-pressed="${guard.filter === key}">${key === "all" ? "" : dot(key)}${name}</button>`).join("")}</div></div>
    ${history.failed && current ? '<p class="q">The latest history couldn’t be loaded. It will try again in a minute.</p>' : ""}
    <div class="lanes"><div class="lane modes-lane"><span>Lookout</span><div>${modeSpans(history.events, span, now, data.mode, today).filter((each) => each.width > 0).map((each) => `<span class="${each.mode ?? ""}" style="left:${each.left.toFixed(2)}%;width:${each.width.toFixed(2)}%">${each.width > 7 && each.mode ? modeName(each.mode) : ""}</span>`).join("")}</div></div>
    ${lanes.map((lane) => `<div class="lane"><b>${esc(lane.name)}</b><div>${lane.gap === null ? "" : `<span class="hole" style="left:${place(lane.gap)}%;right:${(100 - place(Math.min(now, span.to))).toFixed(2)}%"></span>`}${today ? `<span class="now-line" style="left:${place(now)}%"></span>` : ""}${lane.events.map(mark).join("")}</div></div>`).join("")}
    <div class="lane"><span></span><div class="times" aria-hidden="true">${hours.map((hour) => `<span>${hour}</span>`).join("")}</div></div></div>
    ${past}
    <div class="more">${rows.length > 6 ? `<button type="button" class="btn small plain" data-do="show_all">${guard.all ? "Show fewer" : `Show all ${rows.length}`}</button>` : ""}
    ${guard.choosing || guard.day ? `<label class="day">Day<input type="date" data-day max="${dateOf(now, zone)}" value="${guard.day ? dateOf(guard.day, zone) : ""}"></label><button type="button" class="btn small plain" data-do="today">Back to the last 12 hours</button>` : '<button type="button" class="btn small plain" data-do="another_day">Look at another day</button>'}</div></section>`;
}

export function dateOf(time, zone) {
  const { year, month, day } = zoned(time, zone);
  return `${year}-${String(month).padStart(2, "0")}-${String(day).padStart(2, "0")}`;
}

/* ---------- Devices and the test ---------- */

function health({ guard, now, zone }) {
  const { data, test } = guard;
  const { problems = [] } = data;
  const many = problems.length;
  const since = (each) => (each.since ? ` Since ${each.since * 1000 < startOfDay(now, zone) ? `${longDate(each.since * 1000, zone)}, ` : ""}${clock(each.since * 1000, zone)}.` : "");
  const tested = data.tested_at ? `Last tested on ${longDate(data.tested_at * 1000, zone)}.` : "Not tested yet.";
  const calm = data.devices === 0 ? ["No devices have been chosen", ""] : ["Every device is answering", data.devices ? `${data.devices} device${data.devices === 1 ? "" : "s"}. ` : ""];
  const results = test?.results ? `<ul class="results">${test.results.map((each) => `<li class="${each.ok ? "" : "bad"}"><b>${esc(each.name)}</b> <span>${esc(each.text)}</span></li>`).join("") || "<li>There was nothing to test.</li>"}</ul>` : "";
  const button = !data.admin ? "" : test?.stage === "ask" ? '<span class="sure"><span>This makes a short, quiet sound on each siren and speaker, switches the lights and messages each phone.</span><button type="button" class="btn small plain" data-do="run_test">Yes, run it</button><button type="button" class="btn small plain" data-do="end_test">Not now</button></span>'
    : `<button type="button" class="btn small plain" data-do="ask_test" ${test?.stage === "busy" ? "disabled" : ""}>${test?.stage === "busy" ? "Testing…" : "Run a test"}</button>`;
  return `<section class="block health ${many ? "hot" : ""}"><div class="about"><b>${many ? `${many} thing${many === 1 ? " needs" : "s need"} attention` : calm[0]}</b>${many ? problems.map((each) => `<p>${esc(each.text)}${since(each)}</p>`).join("") : ""}<p>${many ? "" : calm[1]}${tested}</p>${test?.error ? `<p>${esc(test.error)}</p>` : ""}${results}</div>${button}</section>`;
}

/* ---------- The page ---------- */

const urgent = ({ live, data }) => (live && data.level === "urgent" ? "urgent" : "");

function modeSwitch({ guard }) {
  const { data, live } = guard;
  return `<div class="modes" role="group" aria-label="Mode">${["off", "night", "away"].map((mode) => `<button type="button" data-do="mode" data-value="${mode}" aria-pressed="${data.mode === mode}" ${live && data.finished && !guard.busy ? "" : "disabled"}>${modeName(mode)}</button>`).join("")}</div>`;
}

const setupButton = (data) => (data.admin && data.finished ? '<button type="button" class="btn small plain" data-do="setup">Setup</button>' : "");

const codePad = (data, code) => `${keypad(data, code)}<button type="button" class="other slim" data-do="cancel_code">${code.mode ? `Keep ${modeName(data.mode)} on` : "Go back"}</button>`;

function codeBox({ guard }) {
  if (!boxed(guard.code) || alarming(guard.data)) return "";
  return `<div class="veil" data-close-code><div class="codebox" role="dialog" aria-modal="true" aria-label="Enter your code">${codePad(guard.data, guard.code)}</div></div>`;
}

function normal(context) {
  const { guard, hass, server, zone } = context;
  const { data } = guard;
  const cameras = camerasOf(data, hass);
  const camera = mainCamera(cameras, data, guard.camera);
  const [title, sub] = headline(context);
  const loud = guard.live && data.finished && data.level === "break_in";
  const head = `<div class="lk-top"><h1>Lookout</h1>${setupButton(data)}${modeSwitch(context)}</div>
    <section class="banner ${loud ? "loud" : urgent(guard)} ${guard.live ? "" : "stale"}"><div class="words"><h2>${esc(title)}</h2><p>${esc(sub)}</p>${notes(context)}</div><div class="acts">${actions(context, camera)}</div></section>`;
  if (!data.finished) return `<div class="lk">${head}${guard.live && data.problems?.length ? health(context) : ""}</div>`;
  const others = cameras.filter((each) => each !== camera);
  const pictures = camera ? `<div class="live ${others.length ? "" : "single"}">${bigPicture(camera, context, guard.live ? (guard.playing === camera.id ? camera.area.text : undefined) : "")}<div class="rung">${ladder(context)}</div>${others.length ? smallPictures(others, context) : ""}</div>` : ladder(context);
  return `<div class="lk">${head}
    <section class="now-block ${guard.live ? "" : "stale"}"><div class="head"><h2>${guard.live ? "Live now" : "Last heard"}</h2><span class="hour">${clock(guard.live ? server * 1000 : guard.heard, zone)}</span></div>${pictures}${tiles(context)}</section>
    ${timeline(context)}${guard.live ? health(context) : ""}${codeBox(context)}</div>`;
}

/** The wall tablet while Lookout is on: everything on one screen, with nothing to scroll to. */
function wall(context) {
  const { guard, hass, zone, now } = context;
  const { data, history } = guard;
  const cameras = camerasOf(data, hass);
  const camera = mainCamera(cameras, data, guard.camera);
  const [title, sub] = headline(context);
  const others = cameras.filter((each) => each !== camera);
  const events = [...history.events].reverse().filter((each) => each.at * 1000 > now - 12 * HOUR).slice(0, 5);
  const saved = events.find((each) => each.id === guard.picked && pictureOf(each, guard));
  const stay = ladder(context, true);
  const big = saved ? `<div class="shot"><div class="still"><img src="${esc(pictureOf(saved, guard))}" data-picture="${esc(saved.id)}" alt="${esc(`Saved picture: ${saved.text}`)}"></div><span class="tag"><b>${clock(saved.at * 1000, zone)}</b> ${esc(saved.text)}</span><button type="button" class="back-live" data-do="back_live">Back to live</button></div>` : camera ? bigPicture(camera, context) : "";
  const trouble = data.problems?.length ? `<div class="sensor hot"><span>Problem</span><b class="small">${esc(data.problems[0].text)}</b>${data.problems.length > 1 ? `<span>And ${data.problems.length - 1} more</span>` : ""}</div>` : "";
  const list = boxed(guard.code) && !alarming(data) ? codePad(data, guard.code)
    : `<h2>${data.mode === "night" ? "Tonight" : "Lately"}</h2><div class="tonight">${events.map((each) => `<button type="button" class="event ${each === saved ? "sel" : ""}" aria-pressed="${each === saved}" data-do="saved" data-value="${esc(each.id)}" ${pictureOf(each, guard) ? "" : "disabled"}><span class="mini">${pictureOf(each, guard) ? `<img src="${esc(pictureOf(each, guard))}" data-picture="${esc(each.id)}" alt="">` : dot(kindOf(each, data.areas))}</span><span class="text"><b>${clock(each.at * 1000, zone)}</b><span>${esc(each.text)}</span></span></button>`).join("") || `<p class="q nothing">${history.failed ? "The history couldn’t be loaded." : history.at ? "Nothing yet." : "Loading…"}</p>`}</div>
      <button type="button" class="other slim" data-do="mode" data-value="off" ${guard.live && !guard.busy ? "" : "disabled"}>Turn ${modeName(data.mode)} off</button>`;
  return `<div class="lk wall ${guard.live ? "" : "stale"}"><div class="main"><div class="banner ${urgent(guard)}"><div class="words"><h1>${esc(title)}</h1><p>${esc(sub)}</p>${notes(context)}</div><div class="acts">${actions(context, camera)}</div></div>
    ${big ? `<div class="live ${others.length ? "" : "single"}">${big}${others.length ? smallPictures(others, context) : ""}</div>` : ""}${stay || tiles(context, trouble)}</div><div class="rail-list">${list}</div></div>`;
}

export const onWall = ({ guard, shape }) => Boolean(guard.data?.tablet && guard.data.finished && guard.data.mode !== "off" && !/phone|tall-screen/.test(shape ?? ""));

export function lookoutPage(context) {
  const { guard } = context;
  const inside = !guard.data ? `<div class="lk"><section class="banner stale"><div class="words"><h2>${waiting[guard.why]}</h2><p>${guard.why === "loading" ? "" : "This page can’t tell what is happening at home. It keeps trying by itself."}</p></div></section></div>`
    : onWall(context) ? wall(context) : normal(context);
  return `<div class="page lookout ${onWall(context) ? "on-wall" : ""}" data-tab="lookout">${top(context)}<main class="body">${inside}</main></div>`;
}

/** Which still pictures and which live camera the screen needs now. */
export function wantedCameras(context, alarm) {
  const { guard, hass, tab } = context;
  if (alarm === "visitor") return { stills: [guard.data.showing.camera], live: guard.data.showing.camera };
  if (!guard.live || !guard.data?.finished) return { stills: [], live: null };
  const cameras = camerasOf(guard.data, hass);
  if (alarm) {
    const camera = guard.data.countdown ? null : alarmCamera(cameras, guard.data);
    return { stills: camera ? [camera.id] : [], live: camera?.id ?? null };
  }
  if (tab !== "lookout") return { stills: [], live: null };
  const main = mainCamera(cameras, guard.data, guard.camera);
  const saved = onWall(context) && guard.history.events.some((each) => each.id === guard.picked && pictureOf(each, guard));
  return { stills: cameras.map((each) => each.id), live: saved ? null : main?.id ?? null };
}

/** The start of a chosen day, or null for one that can't be shown. */
export function dayStart(value, now, zone) {
  const [year, month, day] = String(value).split("-").map(Number);
  if (!year || !month || !day) return null;
  const start = moment(year, month, day, 0, zone);
  return start > now || start < now - 400 * DAY ? null : start;
}
