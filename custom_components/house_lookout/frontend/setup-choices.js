// House Lookout: what setup offers for each question, and what it sends. Nothing here is ever chosen for the user.
import { copy, follow, newId } from "./edit.js";
import { domainOf, humanise, nameOf } from "./logic.js";

const PERSON = /person|people|human|pedestrian|visitor|someone/i;
const NOT_PEOPLE = /vehicle|animal|\bpets?\b|\bdogs?\b|\bcats?\b|package|parcel/i;
const MOVES = ["motion", "occupancy", "presence", "moving"];
const OPENS = ["door", "garage_door", "window", "opening", "lock"];
const COVERS = ["door", "garage", "gate", "window"];
const words = ({ name, entity_id: id }) => `${name ?? ""} ${id.replace(/[._]/g, " ")}`;
const says = (pattern) => (each) => pattern.test(words(each));
const always = () => true;
const domain = (each) => each.domain ?? domainOf(each.entity_id);
const sensesMovement = (each) => MOVES.includes(each.device_class) && !NOT_PEOPLE.test(words(each));

const DOORBELL = (each) => each.device_class === "doorbell" || says(/door ?bell.*(visitor|ring|press|button)|visitor|(ring|press|button).*door ?bell/i)(each);
const sensesPerson = (each) => PERSON.test(words(each)) && (!each.device_class || MOVES.includes(each.device_class));

/** For each kind of question: what could ever be used, and what is worth offering first. */
const OFFERS = {
  people: [["binary_sensor"], sensesPerson],
  movement: [["binary_sensor"], (each) => sensesMovement(each) && !PERSON.test(words(each))],
  upstairs: [["binary_sensor"], sensesMovement],
  opens: [["binary_sensor", "lock", "cover"], (each) => domain(each) === "lock" || (domain(each) === "cover" ? COVERS : OPENS).includes(each.device_class)],
  cameras: [["camera"], always],
  lights: [["light", "switch"], (each) => domain(each) === "light" || says(/light|lamp/i)(each)],
  location: [["device_tracker"], always],
  trackers: [["person", "device_tracker"], always],
  household: [["person", "device_tracker"], (each) => domain(each) === "person"],
  sirens: [["siren", "switch", "media_player"], (each) => (domain(each) === "switch" ? says(/siren|alarm|horn/i)(each) : domain(each) === "siren" || each.device_class !== "tv")],
  speakers: [["media_player", "assist_satellite", "notify"], (each) => (domain(each) === "notify" ? says(/speak|announce|say/i)(each) : each.device_class !== "tv")],
  voice: [["tts"], always],
  follow: [["input_boolean", "switch", "binary_sensor", "schedule", "input_select", "select"], (each) => ["input_boolean", "schedule", "input_select"].includes(domain(each)) || says(/\b(night|bed ?time|bed|sleep(ing)?)\b/i)(each)],
  screen: [["switch"], says(/screen(?! ?saver)|display/i)],
  battery: [["sensor"], (each) => each.device_class === "battery"],
  wake: [["binary_sensor"], sensesMovement],
  charger: [["switch"], says(/charg/i)],
  show_when: [["binary_sensor", "event", "input_boolean"], (each) => DOORBELL(each) || sensesPerson(each) || sensesMovement(each)],
  show_camera: [["camera"], always],
  ai: [["ai_task"], always],
  scripts: [["script"], always],
};

export const KINDS = {
  front: ["Front", "People may walk past, so only someone who stays gets your attention."],
  private: ["Private outside", "Nobody should be here at night, but it still waits before alerting you."],
  car: ["Car", "A door or boot opening is urgent straight away."],
  way_in: ["Way in", "Gives you time to enter your code when you come home."],
  inside: ["Inside", "Can help confirm a break-in."],
};
/** The questions that matter for each kind of area. Anything else is cleared when it is saved. */
const OUTSIDE = ["people", "movement", "cameras", "lights", "times", "hand_siren"];
const ASKS = { front: OUTSIDE, private: OUTSIDE, car: ["opens", "location", ...OUTSIDE], way_in: ["opens", ...OUTSIDE], inside: ["people", "movement", "cameras", "room_lights"] };
export const asks = (area, question) => Boolean(ASKS[area.kind]?.includes(question));

export const PRESETS = { relaxed: [60, 240], balanced: [30, 120], strict: [15, 60] };
export const STEPS = { siren_minutes: [1, 10, 1], entry_seconds: [15, 120, 15], first: [15, 300, 15], second: [30, 600, 30], volume: [10, 100, 10], charge_from: [10, 80, 5], charge_to: [30, 100, 5], days: [1, 60, 1], history_days: [1, 60, 1] };

export const newArea = () => ({ id: newId(), name: "", kind: "", when: "both", people: [], movement: [], opens: [], cameras: [], lights: [], room_lights: [], location: [], times: null, hand_siren: false, sirens: [] });
const untouched = (area) => JSON.stringify({ ...area, id: "" }) === JSON.stringify({ ...newArea(), id: "" });

/* ---------- What can be chosen ---------- */

const voices = (options) => (options.voices ?? []).map((each) => (typeof each === "string" ? { entity_id: each } : { ...each, entity_id: each.entity_id ?? each.id, id: each.entity_id ? each.id : null }))
  .filter((each) => each.entity_id && !options.entities.some((known) => known.entity_id === each.entity_id));
const listed = (options) => [...(options.entities ?? []), ...voices(options)];

export const findRef = (options, ref) => {
  const all = listed(options);
  return (ref.id && all.find((each) => each.id === ref.id)) || all.find((each) => each.entity_id === ref.entity_id) || null;
};
const roomName = (hass, area) => hass?.areas?.[area]?.name ?? area ?? "";

/** The name, room and state of something chosen, whether or not it still exists. */
export function describeRef(hass, options, ref) {
  const found = findRef(options, ref);
  const id = found?.entity_id ?? ref.entity_id;
  const state = hass.states[id];
  const name = found?.name ?? (state ? nameOf(hass, id) : humanise(id));
  return { id, name, room: roomName(hass, found?.area), state: stateNow(hass, state, found?.device_class), gone: !found && !state };
}

const WORDS = {
  opens: ["Closed", "Open"], lock: ["Locked", "Unlocked"], moves: ["Clear now", "Movement now"], plain: ["Off", "On"], battery: ["Fine", "Low"],
};
export function stateNow(hass, state, deviceClass = state?.attributes?.device_class) {
  if (!state || ["unavailable", "unknown"].includes(state.state)) return "Not answering";
  const kind = domainOf(state.entity_id);
  if (["script", "tts", "ai_task", "notify", "scene"].includes(kind)) return "";
  if (kind === "binary_sensor" && ["on", "off"].includes(state.state)) {
    const pair = deviceClass === "lock" ? WORDS.lock : OPENS.includes(deviceClass) ? WORDS.opens : MOVES.includes(deviceClass) ? WORDS.moves : deviceClass === "battery" ? WORDS.battery : WORDS.plain;
    return pair[state.state === "on" ? 1 : 0];
  }
  if (["person", "device_tracker"].includes(kind)) return { home: "Home", not_home: "Out" }[state.state] ?? `At ${state.state}`;
  return hass.formatEntityState?.(state) ?? `${humanise(state.state)}${state.attributes?.unit_of_measurement ?? ""}`;
}

const keyOf = (item) => (typeof item === "string" ? item : (item?.ref ?? item)?.entity_id ?? item?.user_id);

/** What a picker lists: the likely room first, then the rest. */
export function candidates(hass, options, draft, picker, most = 60) {
  const { path, kind, query = "", all = false } = picker;
  const current = follow(draft, path)?.item;
  const chosen = Array.isArray(current) ? current : current ? [current] : [];
  const used = new Set((kind === "household" ? draft.people.flatMap((person) => person.refs) : chosen)
    .map((item) => (item?.ref ?? item)?.entity_id ? findRef(options, item.ref ?? item)?.entity_id ?? keyOf(item) : keyOf(item)));
  const find = query.toLowerCase().split(/\s+/).filter(Boolean);
  const fits = (text) => find.every((word) => text.toLowerCase().includes(word));
  if (["phones", "users"].includes(kind)) {
    const list = kind === "phones" ? options.phones : options.users;
    const found = (list ?? []).filter((each) => !used.has(each.id) && fits(each.name));
    return { near: [], rest: found.map((each) => ({ value: each.id, name: each.name, about: each.admin ? "Administrator" : "" })), more: 0, hidden: 0 };
  }
  const [domains, sensible] = OFFERS[kind];
  const possible = listed(options).filter((each) => domains.includes(domain(each)) && !used.has(each.entity_id));
  const offered = all ? possible : possible.filter(sensible);
  const area = path.startsWith("areas/") ? follow(draft, path.split("/").slice(0, 2).join("/"))?.item : null;
  const rooms = new Set(area ? ["people", "movement", "opens", "cameras", "lights", "room_lights"].flatMap((key) => area[key]).map((ref) => findRef(options, ref)?.area).filter(Boolean) : []);
  const place = area?.name.trim().toLowerCase();
  const near = (each) => rooms.has(each.area) || Boolean(place && `${roomName(hass, each.area)} ${words(each)}`.toLowerCase().includes(place));
  const now = (each) => {
    const state = hass.states[each.entity_id];
    return kind === "people" && ["on", "off"].includes(state?.state) ? (state.state === "on" ? "Someone there now" : "Nobody now") : stateNow(hass, state, each.device_class);
  };
  const same = new Map();
  const label = (each) => each.name || nameOf(hass, each.entity_id);
  for (const each of possible) { const key = `${label(each)}|${each.area}`; same.set(key, (same.get(key) ?? 0) + 1); }
  const found = offered.filter((each) => fits(`${label(each)} ${roomName(hass, each.area)} ${each.entity_id}`))
    .sort((a, b) => near(b) - near(a) || label(a).localeCompare(label(b), "en-GB") || a.entity_id.localeCompare(b.entity_id));
  const shown = found.slice(0, most).map((each) => {
    const room = roomName(hass, each.area);
    const twin = all || !room || same.get(`${label(each)}|${each.area}`) > 1;
    return { near: near(each), value: each.entity_id, name: label(each), about: [room, now(each), twin ? each.entity_id : ""].filter(Boolean).join(" · ") };
  });
  return { near: shown.filter((each) => each.near), rest: shown.filter((each) => !each.near), more: Math.max(0, found.length - most), hidden: possible.length - offered.length };
}

export const canOffer = (options, kind) => listed(options).some((each) => OFFERS[kind][0].includes(domain(each)));

/* ---------- Changing the draft ---------- */

export function put(draft, path, value) {
  const at = path.lastIndexOf("/");
  const owner = at < 0 ? draft : follow(draft, path.slice(0, at))?.item;
  if (owner) owner[path.slice(at + 1)] = value;
}

/** Put a choice where the picker was opened, adding to a list or taking the place of a choice. */
export function pick(draft, options, { path, kind, at }, value) {
  const list = follow(draft, path)?.item;
  const old = at === undefined ? null : list[at];
  let item;
  if (kind === "phones") item = value;
  else if (kind === "users") {
    const user = options.users.find((each) => each.id === value);
    item = old ? { ...old, user_id: value } : { id: newId(), name: user?.name ?? "", user_id: value, screen: null, wake: [], screen_off: 0, battery: null, warn: 20, charger: null, charge_from: 20, charge_to: 85 };
  } else {
    const found = listed(options).find((each) => each.entity_id === value);
    const ref = { id: found?.id ?? null, entity_id: value };
    if (kind === "sirens") item = old ? { ...old, ref, sound: domainOf(value) === "media_player" ? old.sound : null } : { id: newId(), ref, volume: 80, sound: null };
    else if (kind === "speakers") item = old ? { ...old, ref } : { ref, volume: 40 };
    else if (kind === "household") item = { id: newId(), name: found?.name ?? humanise(value), refs: [ref] };
    else if (kind === "show_when" && path === "shows") item = { id: newId(), name: found && DOORBELL(found) ? "Someone’s at the door" : found?.name ?? "", when: ref, camera: null, seconds: 30 };
    else item = ref;
  }
  if (!Array.isArray(list)) put(draft, path, item);
  else if (old) list[at] = item;
  else list.push(item);
}

export function drop(draft, path) {
  const at = path.lastIndexOf("/");
  const [owner, key] = [at < 0 ? draft : follow(draft, path.slice(0, at))?.item, path.slice(at + 1)];
  if (!owner) return;
  if (Array.isArray(owner)) { const { index } = follow(draft, path) ?? {}; if (index >= 0) owner.splice(index, 1); }
  else if (at > 0 && path.startsWith("scripts/")) delete owner[key];
  else owner[key] = null;
}

/** One step up or down. The second alert always comes after the first. */
export function step(draft, path, by) {
  const at = path.lastIndexOf("/");
  const key = path.slice(at + 1);
  const owner = at < 0 ? draft : follow(draft, path.slice(0, at))?.item;
  if (!owner || !STEPS[key]) return;
  const [least, most, size] = STEPS[key];
  owner[key] = Math.min(most, Math.max(least, owner[key] + by * size));
  if (key !== "first" && key !== "second") return;
  if (owner.second <= owner.first) {
    if (key === "first") owner.second = Math.min(STEPS.second[1], (Math.floor(owner.first / 30) + 1) * 30);
    else owner.second += size;
  }
  if (at < 0) owner.preset = "own";
}

/* ---------- Before it is saved ---------- */

const isPlayer = (each) => domainOf(each.ref.entity_id) === "media_player";
export const needsVoice = (draft) => [...draft.night.speakers, ...draft.away.speakers].some(isPlayer);

/** What is sent: names tidied, and answers to questions that no longer apply cleared. */
export function tidy(settings) {
  const draft = copy(settings);
  const trim = (text) => String(text ?? "").trim().replace(/\s+/g, " ");
  const sounds = (list) => list.map((each) => ({ ...each, sound: isPlayer(each) ? trim(each.sound) || null : null }));
  draft.areas = draft.areas.filter((area) => !untouched(area)).map((area) => {
    const kept = { ...area, name: trim(area.name) };
    for (const key of ["people", "movement", "opens", "cameras", "lights", "room_lights", "location"]) if (!asks(area, key)) kept[key] = [];
    if (!asks(area, "times")) kept.times = null;
    if (!asks(area, "hand_siren")) kept.hand_siren = false;
    kept.sirens = kept.hand_siren ? sounds(kept.sirens) : [];
    return kept;
  });
  draft.sirens = sounds(draft.sirens);
  for (const each of [...draft.people, ...draft.tablets, ...draft.shows]) each.name = trim(each.name);
  if (!needsVoice(draft)) draft.voice = null;
  draft.wording = Object.fromEntries(Object.entries(draft.wording).map(([key, text]) => [key, trim(text)]).filter(([, text]) => text));
  return draft;
}

/** The first thing that has to be answered before this can be saved, and where it is. */
export function unfinished(draft) {
  for (const area of draft.areas) {
    const where = { step: "areas", area: area.id };
    if (!area.kind) return { ...where, field: "kind", text: `Choose what kind of place ${area.name || "this"} is.` };
    if (!area.name) return { ...where, field: "name", text: "Give this area a name." };
    if (!area.when) return { ...where, field: "when", text: `Choose when ${area.name} is watched.` };
  }
  for (const person of draft.people) if (!person.name) return { step: "modes", field: `people/${person.id}`, text: "Give everyone who lives here a name." };
  if (draft.night_on.how === "follow" && !draft.night_on.follow) return { step: "modes", field: "night_on", text: "Choose what turns Night on, or choose another way." };
  if (draft.night_on.how === "follow" && !draft.night_on.follow_state) return { step: "modes", field: "night_on", text: "Choose which setting turns Night on." };
  if (draft.night_on.how === "time" && !(draft.night_on.from && draft.night_on.to)) return { step: "modes", field: "night_on", text: "Choose both times for Night." };
  if (draft.night_on.how === "time" && draft.night_on.from === draft.night_on.to) return { step: "modes", field: "night_on", text: "Night has to start and end at different times." };
  for (const tablet of draft.tablets) {
    const where = { step: "tablets", field: `tablets/${tablet.id}` };
    if (!tablet.name) return { ...where, text: "Give each wall tablet a name." };
    if (tablet.charger && !tablet.battery) return { ...where, text: `Choose the battery of ${tablet.name}, so Lookout knows when to charge it.` };
    if (tablet.charger && tablet.charge_to - tablet.charge_from < 10) return { ...where, text: `Charging ${tablet.name} has to stop at least 10% above where it starts.` };
  }
  for (const show of draft.shows) if (!show.when || !show.camera) return { step: "tablets", field: `shows/${show.id}`, text: show.camera ? "Choose what brings the camera up." : "Choose which camera to show." };
  const { how, from, to } = draft.tablet_night;
  if (draft.tablets.length && how === "time" && (!from || !to || from === to)) return { step: "tablets", field: "tablet_night", text: "Choose two different times for showing Lookout on wall tablets." };
  if (draft.ai.on && !draft.ai.ref) return { step: "strict", field: "ai", text: "Choose which AI service checks pictures, or turn it off." };
  return null;
}

/* ---------- From a check to the answer ---------- */

const PLACES = [
  [/\bpractice\b/i, "strict", "practice"], [/\bAI\b/, "strict", "ai"], [/\bvoice\b/i, "sound", "voice"], [/\btablet/i, "tablets", "tablets"], [/\bcode\b/i, "modes", "code"],
  [/\b(backup|neighbour)/i, "sound", "backup", true], [/\bscript/i, "sound", "scripts", true], [/\bsirens?\b/i, "sound", "sirens"], [/\bspeakers?\b/i, "sound", "night_speakers"],
  [/\bphones?\b/i, "sound", "night_phones"], [/upstairs|out of bed/i, "modes", "upstairs"], [/\bnight\b.*\b(turn|time|follow)/i, "modes", "night_on"], [/\b(people|person|locat|lives)/i, "modes", "people"], [/\bareas?\b/i, "areas", null],
];
const QUESTIONS = [[/siren/i, "hand_siren"], [/camera|picture/i, "cameras"], [/light/i, "lights"], [/locat|tracker/i, "location"], [/door|window|lock|boot|open/i, "opens"], [/movement|motion|spot|person/i, "people"], [/sensor/i, "opens"], [/sensor/i, "people"]];

/** Where to put right what a check found. The check may say; otherwise its words are used. */
export function wayTo({ name = "", text = "", step: at, area: id, field }, draft) {
  if (at) return { step: at, area: id ?? null, field: field ?? null, more: true };
  const said = `${name} ${text}`.toLowerCase();
  const holds = (word) => word && ` ${said.replace(/[^\p{L}\p{N}]+/gu, " ")} `.includes(` ${word.toLowerCase().replace(/[^\p{L}\p{N}]+/gu, " ").trim()} `);
  const area = draft.areas.find((each) => each.id === id) ?? [...draft.areas].sort((a, b) => b.name.length - a.name.length).find((each) => holds(each.name));
  if (area) {
    const about = name.toLowerCase().replace(area.name.toLowerCase(), "");
    const question = QUESTIONS.find(([pattern, key]) => asks(area, key) && pattern.test(about))?.[1];
    return { step: "areas", area: area.id, field: question ?? "name" };
  }
  const person = draft.people.find((each) => holds(each.name));
  if (person) return { step: "modes", field: `people/${person.id}` };
  const found = PLACES.find(([pattern]) => pattern.test(name)) ?? PLACES.find(([pattern]) => pattern.test(text));
  if (!found) return null;
  const away = holds("away") && !holds("night") && { night_phones: ["away_phones"], night_speakers: ["away_speakers", true] }[found[2]];
  return { step: found[1], area: null, field: away ? away[0] : found[2], more: away ? away[1] : found[3] };
}
