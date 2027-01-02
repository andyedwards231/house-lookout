// House Lookout: setting up security. Answers go into a draft, and nothing is used until it is saved.
import { copy, follow } from "./edit.js";
import { domainOf, esc } from "./logic.js";
import {
  KINDS, PRESETS, STEPS, asks, canOffer, candidates, describeRef, drop, findRef, needsVoice, newArea, pick, put, step, tidy, unfinished, wayTo,
} from "./setup-choices.js";
import { icon, settingsTabs } from "./views.js";

const DOMAIN = "house_lookout";
const PAGES = [["areas", "Areas"], ["sound", "Alerts and sirens"], ["modes", "Night and Away"], ["strict", "How careful"], ["check", "Check"]];
const INTROS = {
  areas: ["What should Lookout watch?", "Nothing is chosen for you. Lookout only uses what you add here."],
  sound: ["Who should it tell, and how loudly?", "Sirens for a break-in are separate from everyday alerts."],
  modes: ["When should it be on?", "Night is for when you’re asleep. Away is for when nobody is in."],
  tablets: ["Wall tablets", "Everything for the screens on your walls, in one place."],
  strict: ["How careful should it be?", "These settings decide how sure Lookout must be before it disturbs anyone."],
};
const RISKS = {
  signs: ["One faulty sensor could set the sirens off, even in the middle of the night. With two signs, a real break-in still sounds them.", "Use one sign", "Keep two signs"],
  "practice/on": ["Sirens will be able to sound by themselves straight away, before you have seen how Lookout behaves in your home. A mistake could wake you and your neighbours.", "Turn practice off", "Keep practising"],
};
const SPOKEN = {
  lingering: "Someone stays outside", still_there: "They are still there", car_opened: "The car is opened", entry: "A door opens and the code is needed",
  one_sign: "One sign of someone inside", warning: "The warning before sirens", break_in: "A break-in",
};
const SCRIPTS = {
  seen: "When someone is first seen", first: "At the first alert", second: "When it becomes urgent", entry: "When a door opens and the code is needed", break_in: "In a break-in", over: "When it’s over",
};
const NUMBERS = ["No", "One", "Two", "Three", "Four", "Five", "Six", "Seven", "Eight", "Nine"];

const json = JSON.stringify;
const plural = (count, one, many = `${one}s`) => `${count} ${count === 1 ? one : many}`;
export function duration(seconds) {
  if (seconds < 60) return plural(seconds, "second");
  return seconds % 60 ? `${Math.floor(seconds / 60)} min ${seconds % 60} s` : plural(seconds / 60, "minute");
}
const changed = (setup) => json(tidy(setup.draft)) !== setup.saved;
const areaOf = (setup) => setup.draft?.areas.find((area) => area.id === setup.area);
const openArea = (setup) => (setup.step === "areas" ? areaOf(setup) : undefined);

/* ---------- Pieces ---------- */

const button = (action, words, kind = "", data = {}, extra = "") => `<button type="button" class="sbtn ${kind}" data-do="setup-${action}" ${Object.entries(data).map(([key, value]) => `data-${key}="${esc(value)}"`).join(" ")} ${extra}>${words}</button>`;
const cross = (path, name) => `<button type="button" class="sx" data-do="setup-drop" data-path="${esc(path)}" aria-label="Remove ${esc(name)}">${icon("close")}</button>`;
const field = (key, name, help, body) => `<div class="sfield" data-field="${esc(key)}"><div><b>${name}</b>${help ? `<p>${help}</p>` : ""}</div><div>${body}</div></div>`;
const box = (path, label, value, extra = "") => `<input type="text" maxlength="200" data-setup-text="${esc(path)}" aria-label="${esc(label)}" value="${esc(value)}" autocomplete="off" ${extra}>`;

function choice(setup, path, name, options, value, note = "") {
  const risk = setup.confirm === path ? RISKS[path] : null;
  return `<div class="sopts" role="group" aria-label="${esc(name)}">${options.map(([key, words]) => button("set", esc(words), "opt", { path, value: json(key) }, `aria-pressed="${json(key) === json(value)}"`)).join("")}</div>${note ? `<p class="snote">${note}</p>` : ""}
    ${risk ? `<div class="srisk" role="alert"><p>${risk[0]}</p><div class="sopts">${button("keep", risk[2], "go", { path })}${button("confirm", risk[1], "", { path })}</div></div>` : ""}`;
}

function stepper(path, name, value, words) {
  const [least, most] = STEPS[path.split("/").at(-1)];
  const one = (by, sign, word, end) => `<button type="button" data-do="setup-step" data-path="${esc(path)}" data-by="${by}" aria-label="${word}: ${esc(name)}" ${end ? 'aria-disabled="true"' : ""}>${sign}</button>`;
  return `<div class="sstep">${one(-1, "−", "Less", value <= least)}<b role="status">${words}</b>${one(1, "+", "More", value >= most)}</div>`;
}

/* Choosing from Home Assistant */

function pickList(context, path, kind, at) {
  const { picker, draft, options } = context.ui.setup;
  if (picker?.path !== path || picker.kind !== kind || picker.at !== at) return "";
  const { near, rest, more, hidden } = candidates(context.hass, options, draft, picker);
  const row = ({ value, name, about }) => `<button type="button" data-do="setup-picked" data-value="${esc(value)}"><b>${esc(name)}</b>${about ? `<span>${esc(about)}</span>` : ""}</button>`;
  const none = picker.query ? "Nothing matches." : kind === "phones" ? "No phones yet. Sign in to the Home Assistant app on a phone and it will appear here." : hidden ? "Nothing obvious was found." : "There’s nothing more to choose.";
  const entities = !["phones", "users"].includes(kind);
  const area = openArea(context.ui.setup)?.name.trim();
  return `<div class="spick"><div class="sfrom"><span>From your Home Assistant</span><button type="button" class="sx" data-do="setup-unpick" aria-label="Close the list">${icon("close")}</button></div>
    ${entities ? `<div class="sfind"><input type="search" data-setup-search aria-label="Search" placeholder="Search by name or room" value="${esc(picker.query)}" autocomplete="off"></div>` : ""}
    <div class="sfound">${near.length ? `<p>${area ? `Likely for ${esc(area)}` : "Likely"}</p>${near.map(row).join("")}${rest.length ? "<p>Everywhere else</p>" : ""}` : ""}${rest.map(row).join("")}${near.length || rest.length ? "" : `<p role="status">${none}</p>`}${more ? `<p>And ${more} more. Type to narrow it down.</p>` : ""}</div>
    ${hidden && !picker.all ? `<button type="button" class="sall" data-do="setup-all">Not here? Show everything</button>` : ""}</div>`;
}

const opener = (setup, words, path, kind, at, name = words) => {
  const open = setup.picker?.path === path && setup.picker.kind === kind && setup.picker.at === at;
  const data = { path, kind, key: `${path}:${kind}:${at ?? ""}`, ...(at === undefined ? {} : { at }) };
  return button("pick", words, "", data, `aria-expanded="${open}" aria-label="${esc(name)}"`);
};

const missing = (setup, name, path, kind, at) => `<span class="schip gone"><span><b>${esc(name)}</b><small>Not found in Home Assistant</small></span>${opener(setup, "Choose another", path, kind, at, `Choose another instead of ${name}`)}${button("drop", "Remove", "", { path: at === undefined ? path : `${path}/${at}` }, `aria-label="Remove ${esc(name)}"`)}</span>`;

function chip(name, small, path) {
  return `<span class="schip"><span><b>${esc(name)}</b>${small ? `<small>${esc(small)}</small>` : ""}</span>${cross(path, name)}</span>`;
}

const roomNote = ({ name, room }) => (room && !name.toLowerCase().includes(room.toLowerCase()) ? room : "");

/** One or many entities, each with a way to take it off, then a button to add another. */
function entities(context, path, kind, add, name = add) {
  const { setup } = context.ui;
  const value = follow(setup.draft, path)?.item;
  const many = Array.isArray(value);
  const refs = many ? value : value ? [value] : [];
  const chips = refs.map((ref, index) => {
    const about = describeRef(context.hass, setup.options, ref);
    return about.gone ? missing(setup, about.name, path, kind, many ? index : undefined) : chip(about.name, roomNote(about), many ? `${path}/${index}` : path);
  }).join("");
  const gone = refs.some((ref) => describeRef(context.hass, setup.options, ref).gone);
  const list = pickList(context, path, kind) || refs.map((_, index) => pickList(context, path, kind, many ? index : undefined)).find(Boolean) || "";
  return `<div class="sopts">${chips}${many || !gone ? opener(setup, many || !refs.length ? add : "Change", path, kind, undefined, many || !refs.length ? name : `Change, instead of ${describeRef(context.hass, setup.options, refs[0]).name}`) : ""}</div>${list}`;
}

function testButton(setup, what, id, name) {
  const test = setup.tests[`${what}:${id}`];
  return button("test", test?.busy ? "Testing…" : changed(setup) ? "Save and test" : "Test quietly", "", { what, id }, `aria-label="${changed(setup) ? "Save and test" : "Test"} ${esc(name)} quietly" ${test?.busy ? "disabled" : ""}`);
}
const testSaid = (setup, what, id, name = "") => { const test = setup.tests[`${what}:${id}`]; return test?.text ? `<p class="snote ${test.ok ? "" : "sbad"}" role="status">${esc(name ? `${name}: ${test.text}` : test.text)}</p>` : ""; };

function phones(context, path, name) {
  const { setup } = context.ui;
  const chosen = follow(setup.draft, path).item;
  const chips = chosen.map((id, index) => {
    const phone = setup.options.phones.find((each) => each.id === id);
    if (!phone) return missing(setup, "A phone", path, "phones", index);
    return `<span class="schip"><b>${esc(phone.name)}</b><button type="button" class="slink" data-do="setup-test" data-what="phone" data-id="${esc(id)}" aria-label="${changed(setup) ? "Save and test" : "Test"} ${esc(phone.name)}" ${setup.tests[`phone:${id}`]?.busy ? "disabled" : ""}>${changed(setup) ? "Save and test" : "Test"}</button>${cross(`${path}/${index}`, phone.name)}</span>`;
  }).join("");
  return `<div class="sopts">${chips}${opener(setup, "Add a phone", path, "phones", undefined, `Add a phone: ${name}`)}</div>${chosen.map((id) => testSaid(setup, "phone", id, chosen.length > 1 ? setup.options.phones.find((each) => each.id === id)?.name : "")).join("")}${pickList(context, path, "phones") || chosen.map((_, index) => pickList(context, path, "phones", index)).find(Boolean) || ""}`;
}

/** Sirens and speakers: a card each, with its volume, its sound and a quiet test. */
function sounds(context, path, kind, add) {
  const { hass, ui: { setup } } = context;
  const list = follow(setup.draft, path).item;
  const sirens = kind === "sirens";
  return `<div class="sstack">${list.map((each, index) => {
    const about = describeRef(hass, setup.options, each.ref);
    const own = `${path}/${index}`;
    if (about.gone) return missing(setup, about.name, path, kind, index) + pickList(context, path, kind, index);
    const type = domainOf(about.id);
    const how = !sirens ? "Speaks" : type === "media_player" ? "Plays a siren sound" : type === "switch" ? "Switched on and off" : "Siren";
    const loud = type === "siren" || type === "media_player" || type === "assist_satellite";
    const [what, id] = sirens ? ["siren", each.id] : ["speaker", about.id];
    return `<div class="ssound"><div class="shead"><span><b>${esc(about.name)}</b><small>${esc([how, about.room].filter(Boolean).join(", "))}</small></span>${testButton(setup, what, id, about.name)}${cross(own, about.name)}</div>
      ${loud ? `<div class="sline"><span>Volume</span>${stepper(`${own}/volume`, `volume of ${about.name}`, each.volume, `${each.volume}%`)}</div>` : ""}
      ${sirens && type === "media_player" ? `<div class="sline"><span>Sound</span>${choice(setup, `${own}/sound`, `Sound on ${about.name}`, [[null, "Lookout’s siren"], ["", "My own"]], each.sound === null ? null : "")}</div>${each.sound === null ? "" : box(`${own}/sound`, `Your own sound for ${about.name}`, each.sound, 'placeholder="Media file or address"')}` : ""}
      ${testSaid(setup, what, id)}</div>`;
  }).join("")}${opener(setup, add, path, kind)}</div>${pickList(context, path, kind)}`;
}

const more = (setup, about, body) => {
  const open = setup.more || body.includes('class="schip gone"');
  return `<button type="button" class="smore" data-do="setup-more" aria-expanded="${open}"><span><b>More options</b><small>${about}</small></span>${icon(open ? "up" : "down")}</button>${open ? `<div class="scard">${body}</div>` : ""}`;
};

/* ---------- Steps ---------- */

const USES = [["cameras", "camera"], ["people", "person sensor"], ["movement", "movement sensor"], ["opens", "door sensor"], ["location", "tracker"], ["lights", "light"], ["room_lights", "light"]];
export function areaUses(options, area) {
  const some = (count, word) => (count ? [count > 1 ? plural(count, word) : word] : []);
  const kindOf = (ref) => (domainOf(ref.entity_id) === "lock" ? "lock" : findRef(options, ref)?.device_class === "window" ? "window sensor" : "door sensor");
  const parts = USES.filter(([key]) => asks(area, key)).flatMap(([key, word]) => (key === "opens"
    ? ["door sensor", "window sensor", "lock"].flatMap((each) => some(area.opens.filter((ref) => kindOf(ref) === each).length, each)) : some(area[key].length, word)));
  const text = parts.join(", ");
  return text ? text[0].toUpperCase() + text.slice(1) : "Nothing chosen yet";
}
const goneIn = (hass, options, area) => [...USES.filter(([key]) => asks(area, key)).flatMap(([key]) => area[key]), ...(area.hand_siren ? area.sirens.map((each) => each.ref) : [])].some((ref) => describeRef(hass, options, ref).gone);

function areasStep({ hass, ui: { setup } }) {
  const { areas } = setup.draft;
  if (!areas.length) return `<div class="scard sempty"><b>No areas yet</b><p>An area is a place to watch, such as a driveway, a back door or a hallway. One camera or movement sensor is enough to start.</p>${button("new", "Add your first area", "go")}</div>`;
  return `<ul class="slist">${areas.map((area) => `<li><button type="button" data-do="setup-area" data-value="${esc(area.id)}"><span><b>${esc(area.name || "No name yet")}</b><small class="${goneIn(hass, setup.options, area) ? "sbad" : ""}">${goneIn(hass, setup.options, area) ? "Something you chose is missing" : esc(areaUses(setup.options, area))}</small></span><span>${KINDS[area.kind]?.[0] ?? "Not finished"}</span></button></li>`).join("")}</ul>${button("new", "Add another area")}`;
}

function areaPage(context, area) {
  const { setup } = context.ui;
  const path = `areas/${area.id}`;
  const list = (key, name, help, add, kind = key) => (asks(area, key) ? field(key, name, help, entities(context, `${path}/${key}`, kind, add)) : "");
  const car = area.kind === "car";
  const spots = `${list("people", car ? "What spots people near it?" : "What spots people?", "Person detection gives fewer false alerts than movement.", "Add a person sensor")}
    ${list("movement", car ? "What senses movement near it?" : "What senses movement?", area.kind === "inside" ? "Movement or presence sensors in this room." : "Lookout waits twice as long when it can’t tell it’s a person.", "Add a movement sensor")}`;
  const times = asks(area, "times") ? field("times", "How long before it alerts you?", "Only for this area.", `${choice(setup, `${path}/times`, "How long before it alerts you?", [[null, "Same as everywhere"], ["own", "Its own times"]], area.times ? "own" : null, area.times ? "" : `First alert after ${duration(setup.draft.first)}, urgent after ${duration(setup.draft.second)}.`)}
    ${area.times ? `<div class="sline"><span>Alert me after</span>${stepper(`${path}/times/first`, "Alert me after", area.times.first, duration(area.times.first))}</div><div class="sline"><span>Make it urgent after</span>${stepper(`${path}/times/second`, "Make it urgent after", area.times.second, duration(area.times.second))}</div>` : ""}`) : "";
  const main = `${field("name", "Name", "Used in alerts and announcements.", box(`${path}/name`, "Name", area.name, 'data-first'))}
    ${field("kind", "What kind of place is it?", "This decides how it reacts.", choice(setup, `${path}/kind`, "What kind of place is it?", Object.entries(KINDS).map(([key, [name]]) => [key, name]), area.kind, KINDS[area.kind]?.[1]))}
    ${!area.kind ? "" : `${list("opens", "What shows it’s been opened?", car ? "Doors, boot or lock, if your car reports them." : "A door or window sensor, or a lock.", "Add a sensor")}
    ${list("location", "Where is the car?", "Only watched while it’s at home, so opening it at the shops won’t set off an alert.", "Add a tracker")}
    ${car ? "" : spots}
    ${list("cameras", "Which camera shows it?", area.cameras.length > 1 ? "For live pictures and alerts. The first is the main one." : "For live pictures and alerts.", "Add a camera")}
    ${list("lights", "Which lights come on?", "Only at night or when it’s dark.", "Add a light")}
    ${list("room_lights", "Which lights can set off the camera?", "When Home Assistant switches one of these, the camera’s movement alone only counts if it’s still going 15 seconds later. People and other sensors count at once.", "Add a light", "lights")}
    ${field("when", "When is it watched?", "", choice(setup, `${path}/when`, "When is it watched?", [["both", "Night and Away"], ["night", "Night only"], ["away", "Away only"]], area.when, nightWarning(area, setup.draft)))}
    ${asks(area, "hand_siren") ? field("hand_siren", "Can a siren sound here?", "Outside, a siren never sounds by itself.", choice(setup, `${path}/hand_siren`, "Can a siren sound here?", [[true, "When I hold the button"], [false, "Never"]], area.hand_siren)) : ""}
    ${asks(area, "hand_siren") && area.hand_siren ? field("sirens", "Which siren?", "Only for this area.", sounds(context, `${path}/sirens`, "sirens", "Add a siren or speaker")) : ""}`}`;
  return `<div class="scard">${main}</div>${times ? more(setup, car ? "Its own times, and sensors near the car" : "Its own times", `${car ? spots : ""}${times}`) : ""}`;
}

/** Without a sensor upstairs, nothing tells someone who lives here from someone who broke in. */
const nightWarning = (area, draft) => (area.kind === "inside" && ["both", "night"].includes(area.when) && !draft.upstairs.length && area.movement.length + area.people.length
  ? "Without a sensor upstairs, Lookout can’t tell you from a burglar at night. Movement here will only count after a door opens. You can add a sensor under Night and Away." : "");

function soundStep(context) {
  const { setup } = context.ui;
  const { draft, options } = setup;
  return `<div class="scard">
    ${field("sirens", "Break-in sirens", "These sound by themselves, only for a confirmed break-in. A speaker can play a siren sound.", sounds(context, "sirens", "sirens", "Add a siren or speaker"))}
    ${draft.sirens.length ? field("siren_minutes", "Stop the sirens after", "They never start again for the same event.", stepper("siren_minutes", "Stop the sirens after", draft.siren_minutes, plural(draft.siren_minutes, "minute"))) : ""}
    ${field("night_speakers", "At night, speak on", "Says what is happening, at the volume you choose.", sounds(context, "night/speakers", "speakers", "Add a speaker"))}
    ${needsVoice(draft) ? field("voice", "Which voice?", canOffer(options, "voice") ? "Speakers that play media need a voice to read alerts aloud." : "Speakers that play media need a voice. Add a text-to-speech service in Home Assistant first.", entities(context, "voice", "voice", "Choose a voice")) : ""}
    ${field("night_phones", "At night, tell", "", phones(context, "night/phones", "at night"))}
    ${field("away_phones", "When away, tell", "", phones(context, "away/phones", "when away"))}</div>
    ${more(setup, "Speakers when away, a backup phone, your own words and scripts", `${field("away_speakers", "When away, speak on", "Gives time to enter the code, and warns anyone who shouldn’t be there.", sounds(context, "away/speakers", "speakers", "Add a speaker"))}
      ${field("backup", "Backup phone", "Such as a neighbour’s. Only told when someone stays outside or there’s a break-in.", phones(context, "backup", "backup"))}
      ${field("wording", "Your own words", "What Lookout says aloud. Leave one blank to use its own words.", `<div class="sstack">${Object.entries(SPOKEN).map(([key, name]) => `<label class="slabel">${name}${box(`wording/${key}`, name, draft.wording[key] ?? "")}</label>`).join("")}</div>`)}
      ${canOffer(options, "scripts") || Object.keys(draft.scripts).length ? field("scripts", "Your own scripts", "Run something of yours as well, at any of these points.", `<div class="sstack">${Object.entries(SCRIPTS).map(([key, name]) => `<div class="slabel"><span>${name}</span>${entities(context, `scripts/${key}`, "scripts", "Choose a script", `Choose a script: ${name}`)}</div>`).join("")}</div>`) : ""}`)}`;
}

function peopleFields(context) {
  const { setup } = context.ui;
  const { people } = setup.draft;
  return `${field("people", "Who lives here?", "So Lookout knows when everyone has left.", `<div class="sopts">${people.map((person) => chip(person.name || "No name yet", "", `people/${person.id}`)).join("")}${opener(setup, "Add a person", "people", "household")}</div>${pickList(context, "people", "household")}`)}
    ${people.map((person) => field(`people/${person.id}`, `What tracks ${esc(person.name || "this person")}?`, "Any one can show they’re home. All must agree they’re out.", `<div class="sstack">${entities(context, `people/${person.id}/refs`, "trackers", "Add a tracker", `Add a tracker for ${person.name || "this person"}`)}<label class="slabel">Name${box(`people/${person.id}/name`, "Name", person.name)}</label></div>`)).join("")}`;
}

function nightField(context) {
  const { hass, ui: { setup } } = context;
  const { night_on: night } = setup.draft;
  const notes = {
    time: night.from && night.to ? `From ${esc(night.from)} to ${esc(night.to)}, unless Away is on.` : "Unless Away is on.",
    follow: "Choose a switch, a helper or a bedtime mode.", hand: "Only when you tap Night.",
  };
  const time = (key, name) => `<label class="slabel">${name}<input type="time" data-setup-text="night_on/${key}" value="${esc(night[key] ?? "")}"></label>`;
  let rest = "";
  if (night.how === "time") rest = `<div class="stimes">${time("from", "From")}${time("to", "To")}</div>`;
  if (night.how === "follow") {
    const about = night.follow && describeRef(hass, setup.options, night.follow);
    const choices = about && !about.gone ? hass.states[about.id]?.attributes?.options ?? ["on", "off"] : [];
    const words = (each) => ({ on: "On", off: "Off" })[each] ?? each;
    rest = `<div class="sgap">${entities(context, "night_on/follow", "follow", "Choose what to follow")}</div>${choices.length ? `<div class="sline"><span>Night turns on when it’s</span>${choice(setup, "night_on/follow_state", "Night turns on when it’s", choices.map((each) => [each, words(each)]), night.follow_state)}</div>` : ""}`;
  }
  return field("night_on", "Turn Night on", "You can always change it by hand.", `${choice(setup, "night_on/how", "Turn Night on", [["time", "At a time"], ["follow", "With something else"], ["hand", "By hand"]], night.how, notes[night.how])}${rest}`);
}

function codeField(setup) {
  const dots = '<span class="sdots" role="img" aria-label="A code is set"><i></i><i></i><i></i><i></i></span>';
  const entry = (name, label) => `<label class="slabel">${label}<input type="password" inputmode="numeric" pattern="[0-9]*" maxlength="8" autocomplete="new-password" data-code="${name}"></label>`;
  // The page never redraws inside data-keep, so half a code is never lost, copied or kept anywhere else.
  const form = `<div class="scode" data-keep="code">${entry("new", "New code, 4 to 8 numbers")}${entry("again", "The same code again")}<div class="sopts">${button("code-save", "Save code", "go")}${button("code-cancel", "Cancel")}</div></div>`;
  return field("code", "Code", "Stops a break-in alarm, and turns Lookout off on a wall tablet.", `${setup.code ? form : `<div class="sopts">${setup.code_set ? dots : ""}${button("code", setup.code_set ? "Change code" : "Set a code", "", { key: "code" })}</div>`}${setup.codeSaid ? `<p class="snote ${setup.code ? "sbad" : ""}" role="status">${esc(setup.codeSaid)}</p>` : ""}`);
}

const percent = (value) => `${value}%`;

function tabletCard(context, tablet, index) {
  const { setup } = context.ui;
  const path = `tablets/${tablet.id}`;
  const user = setup.options.users.find((each) => each.id === tablet.user_id);
  const label = tablet.name || "this tablet";
  const { screen, battery, charger, warn, charge_from: from, charge_to: to } = tablet;
  const late = Math.max(1, Math.min(warn, from - 5));
  const off = tablet.screen_off ? `After nobody has touched it${tablet.wake.length ? " and nothing has moved there" : ""}. Never during an alarm.` : "Lookout leaves it on. Something else can still turn it off.";
  return `<div class="scard" data-field="${esc(path)}"><div class="shead stitle"><h3>${esc(tablet.name || "New tablet")}</h3>${cross(path, label)}</div>
    ${field(`${path}/name`, "Name", "", box(`${path}/name`, "Tablet name", tablet.name))}
    ${field(`${path}/user`, "Its account", "Who the tablet is signed in to Home Assistant as.", user ? `<span class="schip"><span><b>${esc(user.name)}</b></span></span>${user.admin ? '<p class="snote sbad">This account is an administrator, so the tablet won’t ask for the code. Use an ordinary account instead.</p>' : ""}` : missing(setup, "Its account", "tablets", "users", index) + pickList(context, "tablets", "users", index))}
    ${field(`${path}/screen`, "Screen", "Lets Lookout turn it on for an urgent alert, anything it says aloud, and the cameras below.", entities(context, `${path}/screen`, "screen", "Choose a switch", `Choose a screen switch for ${label}`))}
    ${screen ? `${field(`${path}/wake`, "Turn on when something moves", "Sensors near the tablet.", entities(context, `${path}/wake`, "wake", "Add a sensor", `Add a movement sensor for ${label}`))}
    ${field(`${path}/screen_off`, "Turn the screen off", "", choice(setup, `${path}/screen_off`, `Turn off the screen of ${label}`, [[0, "Never"], [1, "1 min"], [2, "2 min"], [5, "5 min"], [10, "10 min"], [30, "30 min"]], tablet.screen_off, off))}` : ""}
    ${field(`${path}/battery`, "Battery", "", entities(context, `${path}/battery`, "battery", "Choose a sensor", `Choose a battery sensor for ${label}`))}
    ${battery ? `${field(`${path}/charger`, "Charger", "The smart plug it charges from.", `${entities(context, `${path}/charger`, "charger", "Choose a plug", `Choose a charger for ${label}`)}${charger ? `<div class="sline"><span>Start at</span>${stepper(`${path}/charge_from`, `Start charging ${label} at`, from, percent(from))}</div><div class="sline"><span>Stop at</span>${stepper(`${path}/charge_to`, `Stop charging ${label} at`, to, percent(to))}</div><p class="snote">If the battery stops answering for 10 minutes, the tablet may be flat, so it’s charged for up to 4 hours.</p>` : ""}`)}
    ${field(`${path}/warn`, "Warn me when it’s low", "A notification on your phone.", choice(setup, `${path}/warn`, `Warn me when the battery of ${label} is low`, [[0, "Never"], [10, "10%"], [15, "15%"], [20, "20%"], [30, "30%"]], warn, charger && warn && late < warn ? `It starts charging at ${from}%, so you’re only told if it still falls to ${late}%.` : ""))}` : ""}</div>`;
}

/** Cameras that come up on every wall tablet when something happens. */
function showsField(context) {
  const { setup } = context.ui;
  return field("shows", "Doorbell and other cameras", "When a doorbell rings, or a sensor sees a person or movement, every wall tablet shows a camera for a while, then goes back. Add each sensor separately. Movement can go off often, so a person sensor is usually better.", `<div class="sstack">${setup.draft.shows.map((show) => {
    const path = `shows/${show.id}`;
    return `<div class="ssound" data-field="${esc(path)}"><div class="shead"><label class="slabel">Words at the top${box(`${path}/name`, "Words at the top", show.name)}</label>${cross(path, show.name || "this camera")}</div>
      <div class="slabel"><span>When this turns on</span>${entities(context, `${path}/when`, "show_when", "Choose what", "Choose what brings the camera up")}</div>
      <div class="slabel"><span>Show this camera</span>${entities(context, `${path}/camera`, "show_camera", "Choose a camera")}</div>
      <div class="slabel"><span>For</span>${choice(setup, `${path}/seconds`, "How long to show it", [[15, "15 s"], [30, "30 s"], [60, "1 min"], [120, "2 min"]], show.seconds)}</div></div>`;
  }).join("")}${opener(setup, "Add a doorbell, person or motion sensor", "shows", "show_when")}</div>${pickList(context, "shows", "show_when")}`);
}

function tabletsStep(context) {
  const { setup } = context.ui;
  const { draft } = setup;
  return `${draft.tablets.map((tablet, index) => tabletCard(context, tablet, index)).join("")}
    <div class="scard">${field("tablets", draft.tablets.length ? "Another tablet" : "Add your wall tablet", "Give each one its own Home Assistant account.", `<div class="sopts">${opener(setup, "Add a tablet", "tablets", "users")}</div>${pickList(context, "tablets", "users")}`)}</div>
    <div class="scard">${draft.tablets.length ? showsField(context) : ""}${tabletPagesField(context)}
      ${field("hide_sidebar", "Home Assistant’s sidebar", "For wall tablets, and anyone who isn’t an administrator.", choice(setup, "hide_sidebar", "Home Assistant’s sidebar", [[false, "Show"], [true, "Hide"]], draft.hide_sidebar, draft.hide_sidebar ? "Hidden while Lookout is open. The menu button at the top still opens it." : ""))}</div>`;
}

/** When a tablet changes page by itself. There is nothing to ask without one. */
function tabletPagesField({ ui: { setup } }) {
  const { tablets, tablet_night: night, tablet_return: back } = setup.draft;
  if (!tablets.length) return "";
  const time = (key, name) => `<label class="slabel">${name}<input type="time" data-setup-text="tablet_night/${key}" value="${esc(night[key] ?? "")}"></label>`;
  const notes = { night: "It follows Night, however that is turned on.", time: "And whenever Night is on. These times only change the page. They don’t turn Night on." };
  return `${field("tablet_return", "Go back to the first page", "When nobody has touched a wall tablet for this long.", choice(setup, "tablet_return", "Go back to the first page", [[15, "15 s"], [30, "30 s"], [60, "1 min"], [120, "2 min"], [300, "5 min"], [600, "10 min"], [0, "Never"]], back, back ? "At night it goes back to Lookout instead." : "It stays on whichever page was opened, at night too."))}
      ${field("tablet_night", "Show Lookout at night", "Lookout is then a wall tablet’s main page, and the screen is dark.", `${choice(setup, "tablet_night/how", "Show Lookout at night", [["night", "While Night is on"], ["time", "Between set times"]], night.how, notes[night.how])}${night.how === "time" ? `<div class="stimes">${time("from", "From")}${time("to", "To")}</div>` : ""}`)}`;
}

function modesStep(context) {
  const { setup } = context.ui;
  const { draft } = setup;
  const away = { ask: "Sends a notification with a Turn on Away button.", auto: "Waits until nothing has moved inside for 10 minutes, in case someone is still in.", hand: "Only when you tap Away." };
  const hasCar = draft.areas.some((area) => area.kind === "car");
  return `<div class="scard">${peopleFields(context)}${nightField(context)}
    ${field("away_on", "Turn Away on", "When everyone above has left. If a location is old, it asks you.", choice(setup, "away_on", "Turn Away on", [["ask", "Ask me first"], ["auto", "By itself"], ["hand", "By hand"]], draft.away_on, draft.people.length || draft.away_on === "hand" ? away[draft.away_on] : "Add who lives here first. Until then, you turn Away on by hand."))}
    ${field("upstairs", "What shows it’s you at night?", "Movement here first means someone got out of bed, so it isn’t treated as a break-in.", entities(context, "upstairs", "upstairs", "Add a sensor"))}
    ${codeField(setup)}
    ${field("entry_seconds", "Time to enter your code", "After you open a door that is a way in.", stepper("entry_seconds", "Time to enter your code", draft.entry_seconds, duration(draft.entry_seconds)))}</div>
    ${hasCar ? more(setup, "Car reminder", field("car_reminder", "Car reminder", "", choice(setup, "car_reminder", "Car reminder", [[true, "On"], [false, "Off"]], draft.car_reminder, draft.car_reminder ? "Tells you if the car is left unlocked at night." : ""))) : ""}`;
}

function strictStep(context) {
  const { zone, ui: { setup } } = context;
  const { draft, options } = setup;
  const preset = { relaxed: "Good for a busy street.", balanced: "Ignores people walking past.", strict: "Good for a quiet place.", own: "Using the times you set below." };
  const { on, days, until } = draft.practice;
  const ends = on && until * 1000 > Date.now() ? ` Ends on ${new Date(until * 1000).toLocaleDateString("en-GB", { day: "numeric", month: "long", timeZone: zone })}.` : "";
  return `<div class="scard">
    ${field("preset", "Someone staying outside", "Changes the two times below.", choice(setup, "preset", "Someone staying outside", [["relaxed", "Relaxed"], ["balanced", "Balanced"], ["strict", "Strict"], ["own", "My own"]], draft.preset, preset[draft.preset]))}
    ${field("first", "Alert me after", "A notification, and the speaker at night.", stepper("first", "Alert me after", draft.first, duration(draft.first)))}
    ${field("second", "Make it urgent after", "Gets past silent mode and flashes the lights.", stepper("second", "Make it urgent after", draft.second, duration(draft.second)))}
    ${field("signs", "Before sirens sound by themselves", "", choice(setup, "signs", "Before sirens sound by themselves", [[2, "Two signs"], [1, "One sign"]], draft.signs, draft.signs === 2 ? "Two different devices must agree, such as a door opening and then movement. One sign alone only alerts your phone." : "Faster, but one faulty sensor could set the sirens off."))}
    ${field("movers", "Pets or a robot vacuum?", "Anything that moves around inside by itself.", choice(setup, "movers", "Pets or a robot vacuum?", [[true, "Yes"], [false, "No"]], draft.movers, draft.movers ? "Movement alone never sounds a siren or wakes anyone. Before a siren, a door has to open, or two devices that spot people have to agree." : ""))}
    ${field("practice", "Practice", "Shows you what it would have done.", choice(setup, "practice/on", "Practice", [[true, `On, for ${plural(days, "day")}`], [false, "Off"]], on, on ? `You get alerts, but no siren can sound by itself.${ends}` : "Sirens can sound by themselves."))}
    ${canOffer(options, "ai") || draft.ai.on ? field("ai", "AI picture check", "Uses an AI service in Home Assistant.", `${choice(setup, "ai/on", "AI picture check", [[false, "Off"], [true, "On"]], draft.ai.on, draft.ai.on ? "Sends pictures to the service you choose. Describes them, and can make an alert quieter. It can never start an alarm." : "Nothing is sent anywhere.")}${draft.ai.on ? `<div class="sgap">${entities(context, "ai/ref", "ai", "Choose a service")}</div>` : ""}`) : ""}</div>
    ${more(setup, "Length of practice and days of history", `${field("practice_days", "How long to practise", "You can stop sooner.", stepper("practice/days", "How long to practise", days, plural(days, "day")))}
      ${field("history_days", "Keep history for", "Events and pictures. Older ones are deleted.", stepper("history_days", "Keep history for", draft.history_days, plural(draft.history_days, "day")))}`)}`;
}

/* Check */

const needsStart = ({ draft }) => !(draft.finished && draft.practice.on === Boolean(draft.practice.until));

function checkStep({ ui: { setup } }) {
  const { check, tests } = setup;
  const all = tests["all:"];
  const line = ({ ok, name, text }, index, fix) => `<li class="${ok ? "" : "mind"}">${ok ? '<svg class="i" viewBox="0 0 24 24" role="img" aria-label="Fine"><path d="M5 13l4.5 4.5L19 7"/></svg>' : '<svg class="i" viewBox="0 0 24 24" role="img" aria-label="Look at this"><path d="M12 5v9M12 18.5v.1"/></svg>'}<span><b>${esc(name)}</b>${text ? `<small>${esc(text)}</small>` : ""}</span>${fix ? button("fix", "Change this", "", { value: index }, `aria-label="Change this: ${esc(name)}"`) : ""}</li>`;
  const results = all?.results ? `<section class="stested" role="status"><h3>${all.results.every((each) => each.ok) ? "Everything worked" : "What the test found"}</h3><ul class="schecks">${all.results.map((each) => line(each)).join("")}</ul></section>` : all?.text ? `<p class="snote sbad" role="status">${esc(all.text)}</p>` : "";
  if (!check?.checks) return `<div class="scard sempty" role="status"><p>${esc(check?.problem ?? "Checking everything you chose…")}</p>${check?.problem ? button("again", "Check again") : ""}</div>`;
  return `<ul class="schecks">${check.checks.map((each, index) => line(each, index, !each.ok && wayTo(each, setup.draft))).join("")}</ul>${results}`;
}

const codeless = { ok: false, name: "No code set", text: "Without one, only an administrator can stop an alarm.", step: "modes", field: "code" };

function heading(setup) {
  const area = openArea(setup);
  if (area) return [esc(area.name.trim() || "New area"), "Leave anything blank that you don’t have."];
  if (setup.step !== "check") return INTROS[setup.step];
  const checks = setup.check?.checks;
  if (!checks) return ["Check", ""];
  if (setup.check.unfinished) return ["Not finished yet", "There’s something to do before Lookout can start."];
  const mind = checks.filter((each) => !each.ok).length;
  const title = !needsStart(setup) ? "Lookout is set up" : setup.draft.practice.on ? "Ready to practise" : "Ready to start";
  return [title, `Lookout checked everything you chose. ${mind ? `${NUMBERS[mind] ?? mind} ${mind === 1 ? "thing is" : "things are"} worth knowing.` : "It’s all fine."}`];
}

function footer(setup) {
  const busy = setup.saving ? "disabled" : "";
  if (setup.step === "tablets") return `<div class="sfoot">${changed(setup) ? button("save", setup.saving ? "Saving…" : "Save", "go", {}, busy) : button("close", "Done", "go")}</div>`;
  const area = openArea(setup);
  if (area) {
    if (setup.confirm === "area") return `<div class="srisk" role="alert"><p>Remove ${esc(area.name || "this area")}? Lookout will stop watching it.</p><div class="sopts">${button("keep", "Keep it", "go", { path: "area" })}${button("remove-area", "Remove area", "", { sure: 1 }, busy)}</div></div>`;
    return `<div class="sfoot">${button("save-area", setup.saving ? "Saving…" : "Save area", "go", {}, busy)}${button("remove-area", setup.fresh === area.id ? "Don’t add it" : "Remove area", "", { key: "remove-area" }, busy)}</div>`;
  }
  if (setup.step === "check") {
    if (setup.check?.unfinished) return "";
    const test = setup.tests["all:"]?.busy;
    const start = needsStart(setup) ? button("start", setup.saving ? "Starting…" : setup.draft.practice.on ? "Start practice" : "Start Lookout", "go", {}, busy) : button("close", "Done", "go");
    return `<div class="sfoot">${start}${button("test", test ? "Testing…" : "Test everything quietly", "", { what: "all", id: "" }, test ? "disabled" : busy)}</div>`;
  }
  if (setup.step === "areas" && !setup.draft.areas.length && !changed(setup)) return "";
  return `<div class="sfoot">${button("next", setup.saving ? "Saving…" : "Next", "go", {}, busy)}${changed(setup) ? button("save", "Save for now", "", {}, busy) : ""}</div>`;
}

/** The whole of setup. */
export function setupView(context) {
  const { setup } = context.ui;
  const top = (words) => `<div class="stop"><h1>${setup?.draft && !setup.draft.finished && setup.step !== "tablets" ? "Set up Lookout" : "Settings"}</h1>${words}</div>${settingsTabs(setup?.step === "tablets" ? "tablets" : "lookout", context.layout)}`;
  if (!setup?.draft) return `<div class="setup"><main>${top(button("close", "Close"))}<div class="scard sempty" role="status"><p>${esc(setup?.problem ?? "Opening setup…")}</p>${setup?.problem ? button("reload", "Try again") : ""}</div></main></div>`;
  const [title, intro] = heading(setup);
  const steps = { areas: areasStep, sound: soundStep, modes: modesStep, tablets: tabletsStep, strict: strictStep, check: checkStep };
  const area = openArea(setup);
  return `<div class="setup"><main>${top(setup.leaving ? "" : button("close", "Close"))}
    ${setup.leaving ? `<div class="srisk" role="alert"><p>You have changes that aren’t saved.</p><div class="sopts">${button("save-close", setup.saving ? "Saving…" : "Save and close", "go", {}, setup.saving || setup.conflict ? "disabled" : "")}${button("stay", "Keep editing")}${button("leave", "Lose them")}</div></div>` : ""}
    ${setup.conflict ? `<div class="srisk" role="alert"><p><b>Someone else changed these settings.</b> Your changes can’t be saved over theirs. Load the newer version and make them again.</p>${button("reload", "Load the newer version", "go")}</div>` : ""}
    ${setup.problem ? `<div class="srisk said" role="alert"><p><b>${esc(setup.problem)}</b></p></div>` : ""}
    <div class="sframe ${setup.step === "tablets" ? "one" : ""}">${setup.step === "tablets" ? "" : `<nav class="ssteps" aria-label="Setup steps">${PAGES.map(([key, name]) => `<button type="button" data-do="setup-go" data-step="${key}" ${key === setup.step ? 'aria-current="step"' : ""}>${name}</button>`).join("")}</nav>`}
    <div class="spage"><div><h2 tabindex="-1">${title}</h2>${intro ? `<p class="sintro">${intro}</p>` : ""}</div>${area ? areaPage(context, area) : steps[setup.step](context)}${footer(setup)}</div></div></main></div>`;
}

/* ---------- What the buttons do ---------- */

const reason = (error, otherwise) => (error?.code === "unauthorized" || error?.code === "not_allowed" ? "Only an administrator can set up Lookout." : ["invalid", "not_ready", "wait"].includes(error?.code) && error.message ? error.message : otherwise);
const ask = (page, type, data = {}) => page._hass.callWS({ type: `${DOMAIN}/setup/${type}`, ...data });
const focus = (page, selector) => { page._focus = selector; page._draw(); };
const focusKey = (page, key) => focus(page, `[data-key=${json(key)}]`);
const toTop = () => globalThis.scrollTo?.(0, 0);
/** Close anything open that belongs to the page being left. */
const settle = (setup) => Object.assign(setup, { picker: null, confirm: null, problem: null, code: false, codeSaid: null, more: false });

async function load(page, setup) {
  const { settings, revision, code_set: codeSet, options } = await ask(page, "get");
  if (page._ui.setup !== setup) return;
  Object.assign(setup, { draft: copy(settings), saved: json(tidy(settings)), revision, code_set: codeSet, options: { ...options, entities: options.entities ?? [], phones: options.phones ?? [], users: options.users ?? [] } });
}

function show(page, to, area = null) {
  const { setup } = page._ui;
  settle(setup);
  // An area that was opened and left untouched was never wanted.
  setup.draft.areas = setup.draft.areas.filter((each) => each.id === area || tidy({ ...setup.draft, areas: [each] }).areas.length);
  Object.assign(setup, { step: to, area });
  if (to === "check") check(page);
  focus(page, ".setup h2");
  toTop();
}

/** Go to one question and put the keyboard there. */
function lead(page, { step: to, area, field: key, more: hidden }) {
  show(page, to, area ?? null);
  page._ui.setup.more = Boolean(hidden || (area && key === "times"));
  if (key) focus(page, `[data-field=${json(key)}] :is(button,input)`);
}

/** Save the draft. Says whether it worked. */
async function save(page) {
  const { setup } = page._ui;
  if (setup.saving || setup.conflict) return false;
  const settings = tidy(setup.draft);
  const wrong = unfinished(settings);
  if (wrong) { setup.leaving = false; lead(page, wrong); setup.problem = wrong.text; return false; }
  const before = json(setup.draft);
  Object.assign(setup, { saving: true, problem: null });
  page._draw();
  try {
    const { revision } = await ask(page, "save", { revision: setup.revision, settings });
    Object.assign(setup, { revision, saved: json(settings), fresh: null });
    if (json(setup.draft) === before) setup.draft = settings; // Anything typed meanwhile is kept, and not yet saved.
    return true;
  } catch (error) {
    if (error?.code === "conflict") setup.conflict = true;
    else setup.problem = reason(error, "That couldn’t be saved. Try again.");
    toTop();
    setup.leaving = false;
    return false;
  } finally {
    setup.saving = false;
    page._draw();
  }
}

async function check(page) {
  const { setup } = page._ui;
  const settings = tidy(setup.draft);
  const mine = setup.check = {};
  const wrong = settings.areas.length ? unfinished(settings) : { step: "areas", text: "Add an area to watch." };
  page._draw();
  if (wrong) { Object.assign(mine, { unfinished: true, checks: [{ ...wrong, ok: false, name: wrong.text, text: "Lookout can check the rest once this is done." }] }); return; }
  try {
    const { checks } = await ask(page, "check", { settings });
    mine.checks = [...checks, ...(setup.code_set || checks.some((each) => /\bcode\b/i.test(each.name)) ? [] : [codeless])];
  } catch (error) { mine.problem = reason(error, "The check couldn’t be done. Try again."); }
  page._draw();
}

/** Away from here: to the part of Settings that was asked for, or back to the page. */
const close = (page) => { const { leaving } = page._ui.setup ?? {}; page._ui.setup = null; if (leaving === "house") page._do_edit(); else page._draw(); };
/** Wall tablets and Lookout share one draft, so nothing is lost between them. The house pages have their own. */
export function toSettings(page, to) {
  const { setup } = page._ui;
  if (to !== "house") { if (setup.draft && (to === "tablets") !== (setup.step === "tablets")) show(page, to === "tablets" ? to : "areas"); return; }
  setup.leaving = "house";
  if (setup.draft && changed(setup)) focus(page, '[data-do="setup-stay"]'); else close(page);
}

/** Called as handler.call(page, dataset, event). */
export const setupActions = {
  async open({ step: at } = {}) {
    const setup = this._ui.setup = { step: at === "tablets" || PAGES.some(([key]) => key === at) ? at : "areas", area: null, draft: null, tests: {}, more: false };
    this._draw();
    try {
      await load(this, setup);
      if (this._ui.setup === setup && setup.step === "check") check(this);
    } catch (error) { setup.problem = reason(error, "Setup couldn’t be opened. Try again."); }
    this._draw();
  },
  input({ setupSearch, setupText }, { target }) {
    const { setup } = this._ui;
    if (!setup?.draft) return;
    if (setupSearch !== undefined) { if (setup.picker) setup.picker.query = target.value; }
    else if (setupText) put(setup.draft, setupText, target.value);
    else return;
    this._draw();
  },
  change(dataset, event) { setupActions.input.call(this, dataset, event); },

  "setup-reload"() { return setupActions.open.call(this, { step: this._ui.setup?.step }); },
  "setup-close"() { const { setup } = this._ui; if (setup?.draft && changed(setup)) { setup.leaving = true; focus(this, '[data-do="setup-stay"]'); } else close(this); },
  "setup-stay"() { this._ui.setup.leaving = false; focus(this, '[data-do="setup-close"]'); },
  "setup-leave"() { close(this); },
  async "setup-save-close"() { const { setup } = this._ui; if (await save(this) && this._ui.setup === setup) { close(this); this._say("Saved."); } },

  "setup-go"({ step: to }) { show(this, to); },
  "setup-area"({ value }) { show(this, "areas", value); },
  "setup-new"() { const area = newArea(); this._ui.setup.draft.areas.push(area); this._ui.setup.fresh = area.id; show(this, "areas", area.id); focus(this, "[data-first]"); },
  async "setup-save-area"() {
    const { setup } = this._ui;
    const { area } = setup;
    // An area with nothing in it at all would vanish without a word, so ask for the first answer.
    if (!tidy(setup.draft).areas.some((each) => each.id === area)) { setup.problem = "Give this area a name."; focus(this, "[data-first]"); return; }
    if (await save(this) && setup.area === area) { show(this, "areas"); this._say("Saved."); }
  },
  async "setup-remove-area"({ sure }) {
    const { setup } = this._ui;
    const fresh = setup.fresh === setup.area;
    if (!fresh && !sure) { setup.confirm = "area"; focus(this, '[data-do="setup-keep"]'); return; }
    const { area } = setup;
    setup.draft.areas = setup.draft.areas.filter((each) => each.id !== area);
    show(this, "areas");
    if (!fresh && await save(this)) this._say("Removed.");
  },
  async "setup-next"() {
    const { setup } = this._ui;
    const from = setup.step;
    if (changed(setup) && !await save(this)) return;
    if (this._ui.setup === setup && setup.step === from) show(this, PAGES[PAGES.findIndex(([key]) => key === from) + 1][0]);
  },
  async "setup-save"() { if (await save(this)) this._say("Saved."); },

  "setup-pick"({ path, kind, at }) {
    const { setup } = this._ui;
    const index = at === undefined ? undefined : Number(at);
    const same = setup.picker?.path === path && setup.picker.kind === kind && setup.picker.at === index;
    setup.picker = same ? null : { path, kind, at: index, query: "", all: false };
    this._draw();
  },
  "setup-unpick"() { const { picker } = this._ui.setup; this._ui.setup.picker = null; if (picker) focusKey(this, `${picker.path}:${picker.kind}:${picker.at ?? ""}`); },
  "setup-all"() { this._ui.setup.picker.all = true; focus(this, "[data-setup-search]"); },
  "setup-picked"({ value }) {
    const { setup } = this._ui;
    const { picker } = setup;
    if (!picker) return;
    pick(setup.draft, setup.options, picker, value);
    if (picker.kind === "follow") setup.draft.night_on.follow_state = this._hass.states[value]?.attributes?.options ? "" : "on";
    setup.picker = null;
    focusKey(this, `${picker.path}:${picker.kind}:`);
  },
  "setup-drop"({ path }) {
    const { setup } = this._ui;
    setup.picker = null;
    drop(setup.draft, path);
    const parent = Array.isArray(follow(setup.draft, path.slice(0, path.lastIndexOf("/")))?.item) ? path.slice(0, path.lastIndexOf("/")) : path;
    focus(this, `[data-do="setup-pick"][data-path=${json(parent)}]`);
  },

  "setup-set"({ path, value }, _event, sure = false) {
    const { setup } = this._ui;
    const { draft } = setup;
    const want = JSON.parse(value);
    if (!sure && ((path === "signs" && want === 1 && draft.signs !== 1) || (path === "practice/on" && !want && draft.practice.on))) { setup.confirm = path; focus(this, '[data-do="setup-keep"]'); return; }
    setup.confirm = null;
    if (path.endsWith("/times")) { if (want === null || !follow(draft, path).item) put(draft, path, want && { first: draft.first, second: draft.second }); }
    else if (path.endsWith("/sound")) { if (want === null || follow(draft, path).item === null) put(draft, path, want); }
    else {
      if (path === "practice/on" && draft.practice.on !== want) draft.practice.until = null;
      put(draft, path, want);
      if (path === "preset" && PRESETS[want]) [draft.first, draft.second] = PRESETS[want];
    }
    this._draw();
  },
  "setup-confirm"({ path }) { setupActions["setup-set"].call(this, { path, value: { signs: "1", "practice/on": "false" }[path] }, null, true); focus(this, `[data-do="setup-set"][data-path=${json(path)}][aria-pressed="true"]`); },
  "setup-keep"({ path }) { this._ui.setup.confirm = null; focus(this, path === "area" ? '[data-key="remove-area"]' : `[data-do="setup-set"][data-path=${json(path)}][aria-pressed="true"]`); },
  "setup-step"({ path, by }) { step(this._ui.setup.draft, path, Number(by)); this._draw(); },
  "setup-more"() { this._ui.setup.more = !this._ui.setup.more; this._draw(); },

  "setup-code"() { Object.assign(this._ui.setup, { code: true, codeSaid: null }); focus(this, '[data-code="new"]'); },
  "setup-code-cancel"(_dataset, event) { wipe(event); Object.assign(this._ui.setup, { code: false, codeSaid: null }); focusKey(this, "code"); },
  async "setup-code-save"(_dataset, event) {
    const { setup } = this._ui;
    if (setup.codeBusy) return;
    const inputs = codeInputs(event);
    const [code, again] = inputs.map((input) => input.value);
    const say = (text) => { setup.codeSaid = text; this._draw(); };
    if (!/^\d{4,8}$/.test(code)) { say("Use 4 to 8 numbers."); return; }
    if (code !== again) { say("Those two don’t match. Type it again."); inputs[1].value = ""; return; }
    setup.codeBusy = true;
    try {
      await ask(this, "code", { code });
      for (const input of inputs) input.value = "";
      Object.assign(setup, { code: false, code_set: true });
      if (this._ui.setup === setup) { say("Code saved."); focusKey(this, "code"); }
    } catch (error) { say(reason(error, "The code couldn’t be saved. Try again.")); } finally { setup.codeBusy = false; }
  },

  async "setup-test"({ what, id }) {
    const { setup } = this._ui;
    const key = `${what}:${id}`;
    if (setup.tests[key]?.busy) return;
    if (changed(setup) && !await save(this)) return;
    setup.tests[key] = { busy: true };
    this._draw();
    try {
      const { results } = await ask(this, "test", { what, ...(id ? { target: id } : {}) });
      setup.tests[key] = what === "all" ? { results } : { ok: results.every((each) => each.ok), text: results.map((each) => each.text).filter(Boolean).join(" ") || (results.length ? "Done." : "Nothing was tested.") };
    } catch (error) { setup.tests[key] = { ok: false, text: reason(error, "The test couldn’t be done. Try again.") }; }
    this._draw();
  },
  "setup-again"() { check(this); },
  "setup-fix"({ value }) { const { setup } = this._ui; const to = wayTo(setup.check.checks[value], setup.draft); if (to) lead(this, to); },
  async "setup-start"() {
    const { setup } = this._ui;
    if (setup.saving) return;
    if (!tidy(setup.draft).areas.length) { show(this, "areas"); setup.problem = "Add an area to watch first."; return; }
    if (changed(setup) && !await save(this)) return;
    const { on } = setup.draft.practice;
    Object.assign(setup, { saving: true, problem: null });
    this._draw();
    try {
      await ask(this, "finish");
      this._say(on ? "Practice has started." : "Lookout is ready.");
      await load(this, setup);
    } catch (error) { setup.problem = reason(error, "Lookout couldn’t be started. Try again."); toTop(); } finally { setup.saving = false; this._draw(); }
  },
};

const codeInputs = (event) => [...event.target.closest('[data-keep="code"]').querySelectorAll("input")];
const wipe = (event) => { for (const input of codeInputs(event)) input.value = ""; };

/* ---------- How it looks ---------- */

export const SETUP_STYLE = `
.setup{--go:var(--tealink);--on:var(--card);--edge:var(--calm);min-height:100vh;min-height:100dvh;padding:calc(14px + var(--safe-area-inset-top,env(safe-area-inset-top,0px))) clamp(12px,1.3vw,16px) calc(16px + var(--safe-area-inset-bottom,env(safe-area-inset-bottom,0px)));font-size:16px;line-height:1.4;container-type:inline-size}
.setup main{max-width:1248px;margin:0 auto;display:flex;flex-direction:column;gap:16px}
.setup .stop{display:flex;align-items:center;justify-content:space-between;gap:16px}.setup h1{font-size:28px;font-weight:700;letter-spacing:-.02em}
.setup h2{font-size:clamp(28px,4cqw,38px);line-height:1.08;font-weight:700;letter-spacing:-.03em;color:var(--ink);white-space:normal;text-wrap:balance;overflow-wrap:anywhere;outline:0}.setup h3{font-size:20px;font-weight:600}
.setup .sintro{margin-top:8px;font-size:18px;color:var(--soft);max-width:40em}
.setup .sframe{display:grid;grid-template-columns:230px minmax(0,1fr);gap:16px;align-items:start}.setup .spage{display:flex;flex-direction:column;gap:12px;min-width:0}
.setup .sframe.one{grid-template-columns:minmax(0,1fr)}.setup .stitle{padding:18px 0 4px}.setup .schip>:first-child:last-child{padding-right:14px}.setup .ssteps{display:flex;flex-direction:column;gap:4px}.setup .ssteps button{min-height:50px;padding:0 16px;border-radius:14px;font-size:17px;font-weight:600;color:var(--soft)}.setup .ssteps button[aria-current]{background:var(--seg);color:var(--ink)}
.setup .scard{background:var(--card);border-radius:20px;padding:2px clamp(14px,1.5cqw,18px)}.setup .sempty{padding:28px;display:flex;flex-direction:column;align-items:flex-start;gap:16px}.setup .sempty b{font-size:22px}.setup .sempty p{color:var(--soft);max-width:36em}
.setup .sfield{display:grid;grid-template-columns:minmax(0,1fr) minmax(0,1.25fr);gap:10px 20px;align-items:start;padding:14px 0;border-bottom:1px solid var(--line)}.setup .sfield:last-child{border-bottom:0}.setup .sfield>div{min-width:0}.setup .sfield>div:first-child>b{font-size:18px;font-weight:700}.setup .sfield>div:first-child>p{margin-top:3px;font-size:15px;color:var(--soft)}
.setup b{font-weight:700}.setup small{display:block;font-size:15px;font-weight:400;color:var(--soft)}
.setup .sopts{display:flex;flex-wrap:wrap;gap:8px;align-items:center}.setup .sgap{margin-top:12px}
.setup .sbtn{min-height:46px;padding:6px 16px;border:2px solid var(--edge);border-radius:13px;font-weight:600;color:var(--ink);background:transparent;text-align:center}.setup .sbtn:disabled{opacity:.6}
.setup .sbtn.go,.setup .sbtn[aria-pressed=true]{background:var(--go);border-color:var(--go);color:var(--on)}.setup .opt{min-height:48px;border-radius:14px}
.setup .sfoot{display:flex;flex-wrap:wrap;gap:10px}.setup .sfoot .sbtn,.setup .sempty .sbtn{min-height:54px;padding:6px 24px;border-radius:16px;font-size:18px}.setup .spage>.sbtn{align-self:flex-start;min-height:50px;padding:6px 20px;border-radius:16px;font-size:17px}
.setup .snote{margin-top:10px}.setup .sbad{color:var(--heat);font-weight:600}
.setup .schip{display:inline-flex;align-items:center;min-height:46px;max-width:100%;border-radius:13px;background:var(--well);padding-left:14px;line-height:1.2}.setup .schip>:first-child{min-width:0;padding:5px 0;overflow-wrap:anywhere}.setup .schip b{font-weight:600}.setup .schip small{font-size:14px}
.setup .schip.gone{flex-wrap:wrap;gap:8px;background:var(--lit);color:var(--litink);padding:8px 10px 8px 14px}.setup .gone small,.setup .gone .sbtn{color:inherit}.setup .gone .sbtn{border-color:currentColor}
.setup .sx{width:44px;height:46px;display:grid;place-items:center;flex:none;color:var(--soft)}.setup .sx svg{width:18px;height:18px;stroke-width:2.5}.setup .slink{min-height:46px;min-width:44px;padding:0 6px 0 14px;font-weight:600;color:var(--go);text-align:center}
.setup input:is([type=text],[type=search],[type=password],[type=time]){width:100%;min-height:50px;padding:0 16px;border:2px solid var(--edge);border-radius:14px;background:var(--card);color:var(--ink);font-size:18px;font-weight:400}.setup input::placeholder{color:var(--soft);opacity:1}
.setup .sstep{display:inline-flex;align-items:center;gap:6px;background:var(--well);border-radius:16px;padding:5px}.setup .sstep button{width:48px;height:48px;border-radius:12px;background:var(--card);font-size:26px;font-weight:600;text-align:center}.setup .sstep button[aria-disabled]{color:var(--soft);background:none}.setup .sstep b{min-width:104px;text-align:center;font-size:19px}
.setup .sstack{display:flex;flex-direction:column;gap:10px;align-items:stretch}.setup .sstack>.sbtn{align-self:flex-start}
.setup .ssound{background:var(--well);border-radius:16px;padding:12px 14px;display:flex;flex-direction:column;gap:10px}.setup .ssound .sbtn:not([aria-pressed=true]),.setup .ssound .sstep,.setup .ssound .schip{background:var(--card)}.setup .ssound .sstep button{background:var(--well)}.setup .ssound .schip.gone{background:var(--lit)}
.setup .shead{display:flex;align-items:center;gap:8px}.setup .shead>:first-child{flex:1;min-width:0;overflow-wrap:anywhere}.setup .shead .sx{margin-right:-8px}
.setup .sline{display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:8px 14px}.setup .sfield .sopts~.sline,.setup .sgap~.sline{margin-top:12px}
.setup .slabel{display:grid;gap:6px;font-size:15px;color:var(--soft)}.setup .stimes{display:grid;grid-template-columns:1fr 1fr;gap:10px;margin-top:12px;max-width:340px}
.setup .spick{margin-top:10px;border:2px solid var(--edge);border-radius:16px;overflow:hidden;background:var(--card);color:var(--ink);font-size:16px}.setup .sfrom{display:flex;align-items:center;justify-content:space-between;padding-left:16px;font-size:15px;color:var(--soft)}.setup .sfind{padding:0 12px 12px}
.setup .sfound{max-height:380px;overflow:auto}.setup .sfound button,.setup .sall{display:block;width:100%;min-height:52px;padding:7px 16px;border-top:1px solid var(--line);overflow-wrap:anywhere}.setup .sfound b{display:block;font-weight:600}.setup .sfound span{font-size:15px;color:var(--soft)}.setup .sfound p{padding:10px 16px;border-top:1px solid var(--line);font-size:15px;color:var(--soft)}.setup .sall{font-weight:600;color:var(--go)}.setup :is(.sfound button,.sall):focus-visible{outline-offset:-3px}
@media(hover:hover){.setup :is(.sfound button,.sall,.slist button):hover{background:var(--well)}}
.setup .slist{padding:0;list-style:none;background:var(--card);border-radius:22px;overflow:hidden}.setup .slist li+li{border-top:1px solid var(--line)}.setup .slist button{width:100%;min-height:78px;padding:12px 22px;display:flex;flex-wrap:wrap;align-items:center;justify-content:space-between;gap:4px 20px}.setup .slist button:focus-visible{outline-offset:-3px;border-radius:22px}.setup .slist span:first-child{flex:1 1 260px;min-width:0;overflow-wrap:anywhere}.setup .slist b{font-size:19px}.setup .slist small{font-size:16px}.setup .slist .sbad{color:var(--heat);font-weight:600}.setup .slist span:last-child{font-weight:600}
.setup .smore{display:flex;align-items:center;justify-content:space-between;gap:14px;min-height:64px;padding:10px 24px;border-radius:22px;background:var(--seg)}.setup .smore b{font-size:18px}
.setup .said{position:sticky;top:12px;z-index:3}.setup .srisk{background:var(--lit);color:var(--litink);border-radius:16px;padding:14px 18px;display:flex;flex-direction:column;align-items:flex-start;gap:12px}.setup .sfield .srisk{margin-top:12px}.setup .srisk .sbtn:not(.go){color:inherit;border-color:currentColor}
.setup .schecks{padding:0;list-style:none;display:flex;flex-direction:column;gap:10px}.setup .schecks li{background:var(--card);border-radius:18px;padding:16px 20px;display:flex;flex-wrap:wrap;gap:8px 14px;align-items:flex-start}.setup .schecks svg{color:var(--go);stroke-width:2.5}.setup .schecks span{flex:1 1 200px;min-width:0;overflow-wrap:anywhere}.setup .schecks b{font-size:18px}.setup .schecks small{font-size:16px}.setup .schecks .mind{background:var(--lit);color:var(--litink)}.setup .mind :is(small,svg,.sbtn){color:inherit}.setup .mind .sbtn{border-color:currentColor;align-self:center}
.setup .stested{display:grid;gap:10px;margin-top:8px}
.setup .sdots{display:flex;gap:10px;margin-right:10px}.setup .sdots i{width:14px;height:14px;border-radius:7px;background:var(--ink)}.setup .scode{display:grid;gap:12px;max-width:340px}
@container (max-width:760px){.setup .sframe,.setup .sfield{grid-template-columns:minmax(0,1fr)}.setup .sframe{gap:18px}.setup .ssteps{flex-direction:row;flex-wrap:wrap}.setup .ssteps button{white-space:nowrap}}
@container (max-width:460px){.setup .shead{flex-wrap:wrap}.setup .shead>:first-child{flex-basis:calc(100% - 60px)}.setup .shead .sbtn{order:3}.setup .slist button{padding:12px 16px}.setup .slist span:first-child{flex-basis:180px}.setup .smore{padding:10px 16px}.setup .schecks li{padding:14px 16px}}
`;
