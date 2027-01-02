// House Lookout: the Edit page. Changes are made to a draft, and nothing is saved until Save.
import { currencyNow, domainOf, esc, humanise, nameOf, priceUnit, short } from "./logic.js";
import { icon, settingsTabs } from "./views.js";

export const SECTIONS = {
  status: ["Status row", "Mode, rate, usage, heating, parcel, bins"], household: ["Household", ""], rooms: ["Rooms", ""],
  forecast: ["Heating forecast", "Inside, target and outside"], energy: ["Energy", "Costs, prices and what’s using power"], water: ["Water", "Use, price, flow, meter camera"], cars: ["Cars", ""],
};
const SLOTS = {
  weather: "Weather", mode: "House mode", rate: "Electricity rate", demand: "Electricity being used", climate: "Central heating", heating_status: "Heating status",
  parcel: "Parcel box", parcel_alert: "Highlight the parcel box when this is on", parcel_tap: "Tap the parcel box to turn this on or off", bin: "Next bin", bin_when: "Days until the next bin", bin_alert: "Highlight the bin when this is on",
  forecast: "Heating forecast", rates_today: "Today’s prices", rates_tomorrow: "Tomorrow’s prices", cost_electricity: "Electricity cost today", cost_gas: "Gas cost today", use_electricity: "Electricity used today", use_gas: "Gas used today",
  water_meter: "Water meter", water_flow: "Water flow", water_problem: "Water meter problem", water_time: "Time of the last meter reading", water_camera: "Water meter camera",
};
const USES = {
  status: ["mode", "rate", "demand", "climate", "heating_status", "parcel", "parcel_alert", "parcel_tap", "bin", "bin_when", "bin_alert", "weather"],
  forecast: ["forecast", "climate"], energy: ["cost_electricity", "use_electricity", "cost_gas", "use_gas", "rate", "demand", "rates_today", "rates_tomorrow"],
  water: ["water_meter", "water_flow", "water_problem", "water_time", "water_camera"],
};
const LIMITS = { high: "Turn “Using now” yellow above", very_high: "Turn “Using now” red above" };
const POWERS = [300, 500, 800, 1000, 1200, 1500, 2000, 2500, 3000, 4000, 5000, 7500, 10000, 15000];
const READINGS = { temperature: "Temperature", humidity: "Humidity", light_level: "Light level" };
const STYLES = { toggle: "On and off switch", slider: "Slider", target: "Set with − and +" };
const THEMES = { home_assistant: "Same as Home Assistant", auto: "Dark after sunset", light: "Light", dark: "Dark" };
const HOUSEHOLD = { tiles: "Tiles, one each", clock: "Family clock" };
const KINDS = { light: "Light", fan: "Fan", switch: "Switch", input_boolean: "Switch", climate: "Heating", number: "Number", input_number: "Number" };
const READING_DOMAINS = { temperature: ["sensor", "climate"], humidity: ["sensor", "climate"], light_level: ["sensor"], detail: ["sensor", "binary_sensor"] };

export const copy = (value) => JSON.parse(JSON.stringify(value));
export const newId = () => `x${Array.from(crypto.getRandomValues(new Uint8Array(6)), (byte) => byte.toString(16).padStart(2, "0")).join("")}`;

/* ---------- Changing the draft ---------- */

/** The list and item behind a path such as "rooms/kitchen/controls/lamp/details/0". */
export function follow(draft, path) {
  let [list, index, item] = [null, -1, draft];
  for (const step of String(path).split("/")) {
    if (Array.isArray(item)) {
      list = item;
      index = item.findIndex((each) => (each.id ?? each.key) === step);
      if (index < 0 && /^\d+$/.test(step)) index = Number(step);
      item = item[index];
    } else item = item?.[step];
    if (item === undefined) return null;
  }
  return { list, index, item };
}

export function move(draft, path, by) {
  const found = follow(draft, path);
  const to = found ? found.index + by : -1;
  if (!found?.list || to < 0 || to >= found.list.length) return false;
  found.list.splice(to, 0, ...found.list.splice(found.index, 1));
  return true;
}

const forget = (draft, ref) => { if (["light", "fan"].includes(domainOf(ref.entity_id))) draft.removed.push({ id: ref.id, entity_id: ref.entity_id }); };

export function remove(draft, path) {
  const found = follow(draft, path);
  if (!found?.list) return;
  const [gone] = found.list.splice(found.index, 1);
  if (/^rooms\/[^/]+\/controls\/[^/]+$/.test(path)) forget(draft, gone.ref);
}

export function newControl(entityId, id, styles) {
  const domain = domainOf(entityId);
  return { id: newId(), name: null, ref: { id: id ?? null, entity_id: entityId }, style: styles[domain][0], light: domain === "light", details: [] };
}

/** Put the chosen entity where the picker was opened. */
export function choose(draft, path, entityId, styles) {
  const ref = { id: null, entity_id: entityId };
  const adding = path.match(/^(people|places|cars|devices|rooms\/[^/]+\/controls|.*\/details)\/\+$/)?.[1];
  if (adding) {
    const { item: list } = follow(draft, adding);
    if (adding === "people") list.push({ id: newId(), name: null, ref, tracker: null });
    else if (adding === "places") list.push({ id: newId(), ref, name: humanise(entityId) });
    else if (adding === "cars") list.push({ id: newId(), name: "Car", battery: ref, range: null });
    else if (adding === "devices") list.push({ id: newId(), name: humanise(entityId).replace(/ power$/i, "").slice(0, 60), power: ref });
    else if (adding.endsWith("details")) list.push({ ref, label: "" });
    else list.push(newControl(entityId, null, styles));
    return;
  }
  const at = path.lastIndexOf("/");
  const owner = follow(draft, path.slice(0, at)).item;
  const key = path.slice(at + 1);
  if (key === "ref" && owner.style) {
    forget(draft, owner.ref);
    if (!styles[domainOf(entityId)].includes(owner.style)) owner.style = styles[domainOf(entityId)][0];
    if (domainOf(entityId) === "light") owner.light = true;
    else if (domainOf(owner.ref.entity_id) === "light") owner.light = false;
  }
  owner[key] = ref;
}

/** Link a room to an area. A room being set up starts with the area's lights and fans. */
export function linkArea(draft, roomId, areaId, areas, styles) {
  const room = follow(draft, `rooms/${roomId}`).item;
  room.area_id = areaId || null;
  const area = areas.find((each) => each.area_id === areaId);
  if (!area) return;
  if (!room.name || room.name === "New room") room.name = area.name;
  if (room.controls.length) return;
  const used = usedEntities(draft);
  room.controls = area.items.filter(({ entity_id: id }) => ["light", "fan"].includes(domainOf(id)) && !used.has(id)).map(({ entity_id: id, id: key }) => newControl(id, key, styles));
}

export const usedEntities = (draft) => new Set(draft.rooms.flatMap((room) => room.controls.map((control) => control.ref.entity_id)));

/** Where a missing entity sits in the draft, or null when it has already been dealt with. */
export function problemPath(draft, problem) {
  const base = { slot: "slots", person: `people/${problem.id}`, place: `places/${problem.id}`, car: `cars/${problem.id}`, device: `devices/${problem.id}`, room: `rooms/${problem.id}`, control: `rooms/${problem.room}/controls/${problem.id}` }[problem.kind];
  const owner = follow(draft, base)?.item;
  if (!owner) return null;
  if (problem.key === "detail") {
    const index = owner.details.findIndex((detail) => detail.ref.entity_id === problem.entity_id);
    return index < 0 ? null : { path: `${base}/details/${index}/ref`, whole: `${base}/details/${index}` };
  }
  if (owner[problem.key]?.entity_id !== problem.entity_id) return null;
  return { path: `${base}/${problem.key}`, whole: problem.key === "ref" || problem.kind === "device" ? base : null };
}

export function dropProblem(draft, problem) {
  const found = problemPath(draft, problem);
  if (!found) return;
  if (found.whole) { remove(draft, found.whole); return; }
  const at = found.path.lastIndexOf("/");
  follow(draft, found.path.slice(0, at)).item[found.path.slice(at + 1)] = null;
}

export function problemTitle({ kind, key, about, entity_id: id, reason }) {
  const reading = READINGS[key]?.toLowerCase();
  const thing = { slot: SLOTS[key], room: `The ${reading} sensor for ${about.room}`, car: `The ${key} sensor for ${about.of}`, device: `The power sensor for ${about.of}` }[kind]
    ?? (key === "tracker" ? `The phone tracker for ${about.of ?? humanise(id)}` : key === "detail" ? `A reading for ${about.of ?? "a control"} in ${about.room}` : `${about.name ?? humanise(id)}${about.room ? ` in ${about.room}` : ""}`);
  return `${thing} ${reason === "disabled" ? "is turned off in Home Assistant" : "no longer exists"}`;
}

export const pickerDomains = (path, editor) => {
  const key = path.split("/").at(-1);
  if (path.startsWith("slots/")) return editor.slot_domains[key];
  if (path.startsWith("places/")) return ["zone"];
  if (path.startsWith("people/")) return key === "tracker" ? ["device_tracker"] : ["person", "device_tracker"];
  if (path.startsWith("cars/") || path.startsWith("devices/")) return ["sensor"];
  if (path.includes("/details/")) return READING_DOMAINS.detail;
  return READING_DOMAINS[key] ?? Object.keys(editor.control_styles);
};

export function findEntities(hass, domains, query, most = 60) {
  const words = query.toLowerCase().split(/\s+/).filter(Boolean);
  const matches = Object.keys(hass.states)
    .filter((id) => domains.includes(domainOf(id)) && !hass.entities?.[id]?.hidden)
    .map((id) => ({ id, name: nameOf(hass, id) }))
    .filter(({ id, name }) => { const all = `${name} ${id}`.toLowerCase(); return words.every((word) => all.includes(word)); })
    .sort((a, b) => a.name.localeCompare(b.name, hass.locale?.language) || a.id.localeCompare(b.id));
  return { shown: matches.slice(0, most), more: Math.max(0, matches.length - most) };
}

/** What still needs putting right before the draft can be saved. */
export function unnamed(draft) {
  for (const [key, word] of [["rooms", "room"], ["cars", "car"], ["places", "place"], ["devices", "device"]]) if (draft[key].some((item) => !item.name?.trim())) return `Give every ${word} a name first.`;
  if (draft.limits && draft.limits.very_high <= draft.limits.high) return "“Using now” has to turn red at a higher level than it turns yellow.";
  const { low = null, high = null } = draft.rate_limits ?? {};
  if (low !== null && high !== null && high < low) return "The electricity rate has to turn red at a higher price than it turns green.";
  return null;
}

/* ---------- Drawing it ---------- */

const button = (action, path, words, kind = "", extra = "") => `<button class="pill ${kind}" data-do="${action}" data-path="${esc(path)}" ${extra}>${words}</button>`;
function mover(path, index, count, name) {
  const one = (by, sign, word, off) => `<button class="ico" data-do="move" data-path="${esc(path)}" data-by="${by}" data-key="${esc(`${path}:${by}`)}" aria-label="Move ${esc(name)} ${word}" ${off ? "disabled" : ""}>${icon(sign)}</button>`;
  return `<span class="move">${one(-1, "up", "up", index === 0)}${one(1, "down", "down", index === count - 1)}</span>`;
}
const textBox = (path, label, value, hint = "") => `<label class="name">${label}<input type="text" maxlength="60" data-text="${esc(path)}" value="${esc(value ?? "")}" placeholder="${esc(hint)}" autocomplete="off"></label>`;
const known = (hass, ref) => (hass.states[ref.entity_id] ? nameOf(hass, ref.entity_id) : `${humanise(ref.entity_id)}, not found`);

function field(hass, path, label, ref, optional = true) {
  return `<div class="field"><div><b>${label}</b><div class="q sm">${ref ? esc(known(hass, ref)) : "Not chosen"}</div></div><span class="group">${ref && optional ? `<button class="ico" data-do="clear" data-path="${esc(path)}" aria-label="Clear ${esc(label)}">${icon("close")}</button>` : ""}${button("pick", path, ref ? "Change" : "Choose", "", `aria-label="${ref ? "Change" : "Choose"} ${esc(label)}"`)}</span></div>`;
}

function describe(draft, key) {
  const count = (list, one, many) => `${list.length} ${list.length === 1 ? one : many}`;
  if (key === "household") return `${count(draft.people, "person", "people")}, with battery and location`;
  if (key === "rooms") return `${count(draft.rooms, "room", "rooms")}, linked to your areas`;
  if (key === "cars") return draft.cars.map((car) => car.name).join(", ") || "None yet";
  return SECTIONS[key][1];
}

function sectionList(draft, ui) {
  return `<section class="card"><div class="row"><h2>On the Home page</h2><span class="q sm">Tap one to change what’s in it</span></div>${draft.sections.map(({ key, visible }, index) => {
    const [name] = SECTIONS[key];
    return `<div class="item ${ui.editor.section === key ? "sel" : ""}"><button class="open" data-do="section" data-value="${key}" aria-pressed="${ui.editor.section === key}"><b>${name}</b><span class="q sm">${esc(describe(draft, key))}</span></button>${mover(`sections/${key}`, index, draft.sections.length, name)}<button class="flip ${visible ? "on" : ""}" role="switch" aria-checked="${visible}" aria-label="Show ${name}" data-do="show" data-path="sections/${key}"><span class="sw"><i></i></span></button></div>`;
  }).join("")}<p class="q sm">Rooms and the heating forecast go in the wide middle column. The others share the sides, in this order.</p>
  <label class="name">Colours<select data-select="theme">${Object.entries(THEMES).map(([key, name]) => `<option value="${key}" ${draft.theme === key ? "selected" : ""}>${name}</option>`).join("")}</select></label></section>`;
}

function peopleEditor(hass, draft) {
  return `<h2>Household</h2><label class="name">Show people as<select data-select="household">${Object.entries(HOUSEHOLD).map(([key, name]) => `<option value="${key}" ${draft.household === key ? "selected" : ""}>${name}</option>`).join("")}</select></label>${draft.household === "clock" ? '<p class="q sm">The clock always has Home, Driving, Out and No location, and room for four more places. The ones named below come first.</p>' : ""}${draft.people.map((person, index) => {
    const path = `people/${person.id}`;
    const name = person.name ?? nameOf(hass, person.ref.entity_id);
    return `<div class="box"><div class="row">${textBox(`${path}/name`, "Name", person.name, nameOf(hass, person.ref.entity_id))}${mover(path, index, draft.people.length, name)}</div>${field(hass, `${path}/ref`, "Person", person.ref, false)}${field(hass, `${path}/tracker`, "Phone, for battery and driving", person.tracker)}${button("remove", path, `Remove ${esc(name)}`)}</div>`;
  }).join("")}${draft.people.length < 10 ? button("pick", "people/+", "Add a person", "d") : '<p class="q sm">Ten people is the most that fit.</p>'}
  <h2>Place names</h2><p class="q sm">Give a zone a shorter name.</p>${draft.places.map((place) => {
    const path = `places/${place.id}`;
    return `<div class="box"><div class="row">${textBox(`${path}/name`, esc(known(hass, place.ref)), place.name)}${button("remove", path, "Remove")}</div></div>`;
  }).join("")}${button("pick", "places/+", "Add a place name")}`;
}

function roomList(draft) {
  return `<h2>Rooms</h2>${draft.rooms.map((room, index) => `<div class="item"><button class="open" data-do="open_room" data-value="${esc(room.id)}"><b>${esc(room.name || "No name yet")}</b><span class="q sm">${room.controls.length === 1 ? "1 control" : `${room.controls.length} controls`}</span></button>${mover(`rooms/${room.id}`, index, draft.rooms.length, room.name)}${button("open_room", "", "Change", "w", `data-value="${esc(room.id)}" aria-label="Change ${esc(room.name)}"`)}</div>`).join("")}${button("add_room", "", "Add a room", "d")}`;
}

function controlEditor(hass, room, each, index, styles, ui) {
  const path = `rooms/${room.id}/controls/${each.id}`;
  const domain = domainOf(each.ref.entity_id);
  const name = each.name ?? (hass.states[each.ref.entity_id] ? nameOf(hass, each.ref.entity_id) : humanise(each.ref.entity_id));
  const open = ui.editor.control === each.id;
  const kinds = styles[domain];
  return `<div class="${open ? "box" : ""}"><div class="item"><button class="open" data-do="open_control" data-value="${esc(each.id)}" aria-expanded="${open}"><b>${esc(name)}</b><span class="q sm">${hass.states[each.ref.entity_id] ? `${KINDS[domain]}${each.details.length ? ", with a reading" : ""}` : "Not found"}</span></button>${mover(path, index, room.controls.length, name)}<button class="ico" data-do="remove" data-path="${esc(path)}" aria-label="Remove ${esc(name)}">${icon("close")}</button></div>
    ${open ? `${textBox(`${path}/name`, "Name", each.name, nameOf(hass, each.ref.entity_id))}${field(hass, `${path}/ref`, "Device", each.ref, false)}
      ${kinds.length > 1 ? `<label class="name">Shown as<select data-select="${esc(`${path}/style`)}">${kinds.map((kind) => `<option value="${kind}" ${each.style === kind ? "selected" : ""}>${STYLES[kind]}</option>`).join("")}</select></label>` : ""}
      ${["switch", "input_boolean"].includes(domain) ? `<label class="tick"><input type="checkbox" data-tick="${esc(`${path}/light`)}" ${each.light ? "checked" : ""}>Count this as a light</label>` : ""}
      ${each.details.map((detail, i) => `<div class="field"><div><b>${esc(known(hass, detail.ref))}</b>${textBox(`${path}/details/${i}/label`, "Label (optional)", detail.label)}</div>${button("remove", `${path}/details/${i}`, "Remove")}</div>`).join("")}
      ${each.details.length < 4 ? button("pick", `${path}/details/+`, "Add a reading, such as power or battery") : ""}` : ""}</div>`;
}

function roomEditor(hass, draft, room, ui) {
  const { editor } = ui;
  const path = `rooms/${room.id}`;
  const used = usedEntities(draft);
  const offered = (editor.areas.find((area) => area.area_id === room.area_id)?.items ?? []).filter(({ entity_id: id }) => !used.has(id));
  return `<div class="row"><h2>${esc(room.name || "New room")}</h2>${button("open_room", "", "All rooms")}</div>${textBox(`${path}/name`, "Name", room.name)}
    <label class="name">Area in Home Assistant<select data-area="${esc(room.id)}"><option value="">No area</option>${editor.areas.map((area) => `<option value="${esc(area.area_id)}" ${area.area_id === room.area_id ? "selected" : ""}>${esc(area.name)}</option>`).join("")}</select></label>
    <p class="q sm">New lights and fans in this area appear by themselves. Switches are only suggested.</p>
    <div>${Object.entries(READINGS).map(([key, name]) => field(hass, `${path}/${key}`, name, room[key])).join("")}</div>
    <h2>Controls</h2>${room.controls.map((each, index) => controlEditor(hass, room, each, index, editor.control_styles, ui)).join("") || '<p class="q sm">None yet.</p>'}${button("pick", `${path}/controls/+`, "Add a device", "d")}
    ${offered.length ? `<h2>Also in this area</h2>${offered.map(({ id, entity_id: entity }) => `<div class="field"><div><b>${esc(nameOf(hass, entity))}</b><div class="q sm">${KINDS[domainOf(entity)]}</div></div>${button("offer", path, "Add", "", `data-value="${esc(entity)}" data-entry="${esc(id)}" aria-label="Add ${esc(nameOf(hass, entity))}"`)}</div>`).join("")}` : ""}
    ${button("remove_room", path, "Remove this room")}`;
}

function carsEditor(hass, draft) {
  return `<h2>Cars</h2>${draft.cars.map((car, index) => {
    const path = `cars/${car.id}`;
    return `<div class="box"><div class="row">${textBox(`${path}/name`, "Name", car.name)}${mover(path, index, draft.cars.length, car.name)}</div>${field(hass, `${path}/battery`, "Battery", car.battery)}${field(hass, `${path}/range`, "Range", car.range)}${button("remove", path, `Remove ${esc(car.name)}`)}</div>`;
  }).join("")}${draft.cars.length < 6 ? button("pick", "cars/+", "Add a car by its battery", "d") : ""}`;
}

function devicesEditor(hass, draft) {
  return `<h2>What’s using electricity</h2><p class="q sm">Add each thing with a power sensor. The biggest come first on the Energy and water page, and the rest shows as “Not measured”. Add each plug once.</p>${draft.devices.map((device, index) => {
    const path = `devices/${device.id}`;
    return `<div class="box"><div class="row">${textBox(`${path}/name`, "Name", device.name)}${mover(path, index, draft.devices.length, device.name)}</div>${field(hass, `${path}/power`, "Power", device.power, false)}${button("remove", path, `Remove ${esc(device.name)}`)}</div>`;
  }).join("")}${draft.devices.length < 20 ? button("pick", "devices/+", "Add a device by its power sensor", "d") : '<p class="q sm">Twenty is the most there can be.</p>'}`;
}

const priceEditor = (price) => `<div class="box"><label class="name">Price of a cubic metre of water${currencyNow() ? `, in ${esc(currencyNow())}` : ""}<input type="text" inputmode="decimal" maxlength="12" data-amount="water_price" value="${price ?? ""}" placeholder="Not set" autocomplete="off"></label><p class="q sm">Add the sewerage price to it if you pay that too. Without a price, water is shown by how much was used.</p></div>`;

const RATES = { low: "Turn the rate green below", high: "Turn the rate red above" };
const rateEditor = (limits) => `<div class="box">${Object.entries(RATES).map(([key, label]) => `<label class="name">${label}${priceUnit() ? `, in ${esc(priceUnit())}` : ""}<input type="text" inputmode="text" maxlength="12" data-amount="rate_limits/${key}" data-any value="${limits[key] ?? ""}" placeholder="Not set" autocomplete="off"></label>`).join("")}<p class="q sm">In between, it looks as usual. The price charts use the same colours. Leave either one empty to do without it.</p></div>`;

/** A typed amount: empty is null, and anything that isn’t a sensible price is undefined. An electricity rate can be nothing, or less. */
export function amount(typed, any = false) {
  if (!typed.trim()) return null;
  const value = Number(typed.trim().replace(",", ".").replace("−", "-"));
  if (any === true) return Math.abs(value) <= 100_000 ? value : undefined;
  return value > 0 && value <= 1000 ? value : undefined;
}

function limitsEditor(limits) {
  const choices = [...new Set([...POWERS, ...Object.values(limits)])].sort((a, b) => a - b);
  return `<div class="box">${Object.entries(LIMITS).map(([key, label]) => `<label class="name">${label}<select data-number data-select="limits/${key}">${choices.map((power) => `<option value="${power}" ${power === limits[key] ? "selected" : ""}>${power < 1000 ? `${power} W` : `${short(power / 1000, 2)} kW`}</option>`).join("")}</select></label>`).join("")}<p class="q sm">It changes after 30 seconds, so short bursts are ignored.</p></div>`;
}

function details(hass, draft, ui) {
  const { section, room: roomId } = ui.editor;
  if (section === "household") return peopleEditor(hass, draft);
  if (section === "cars") return carsEditor(hass, draft);
  if (section === "rooms") {
    const room = draft.rooms.find((each) => each.id === roomId);
    return room ? roomEditor(hass, draft, room, ui) : roomList(draft);
  }
  return `<h2>${SECTIONS[section][0]}</h2><div>${USES[section].map((key) => field(hass, `slots/${key}`, SLOTS[key], draft.slots[key])).join("")}</div>${["status", "energy"].includes(section) && ["rate", "rates_today", "rates_tomorrow"].some((key) => draft.slots[key]) ? rateEditor(draft.rate_limits) : ""}${section === "status" && draft.slots.demand ? limitsEditor(draft.limits) : ""}${section === "energy" ? devicesEditor(hass, draft) : section === "water" ? priceEditor(draft.water_price) : ""}`;
}

function picker(hass, ui) {
  const { path, query } = ui.editor.picker;
  const { shown, more } = findEntities(hass, pickerDomains(path, ui.editor), query);
  return `<div class="veil" data-veil><div class="picker" role="dialog" aria-modal="true" aria-label="Choose from Home Assistant"><div class="row"><h2>Choose from Home Assistant</h2><button class="ico" data-do="unpick" aria-label="Close">${icon("close")}</button></div>
    <input type="search" data-search aria-label="Search" placeholder="Search by name" value="${esc(query)}" autocomplete="off"><div class="found">${shown.map(({ id, name }) => `<button data-do="picked" data-value="${esc(id)}"><b>${esc(name)}</b><span class="q sm">${esc(id)}</span></button>`).join("") || '<p class="q">Nothing matches.</p>'}</div>${more ? `<p class="q sm">And ${more} more. Type to narrow it down.</p>` : ""}</div></div>`;
}

export function editView({ hass, ui }) {
  const { editor } = ui;
  if (!editor.draft) return `<div class="editor"><div class="row"><h1>Settings</h1>${button("cancel", "", "Close", "w")}</div>${settingsTabs("house")}<div class="card fill" role="status"><p class="q">${esc(editor.problem ?? "Opening the editor…")}</p></div></div>`;
  const { draft } = editor;
  const problems = editor.problems.map((problem, index) => ({ problem, index })).filter(({ problem }) => problemPath(draft, problem));
  const actions = editor.leaving
    ? `<span class="q">Lose your changes?</span>${button("stay", "", "Keep editing", "w")}${button("leave", "", "Lose them", "d")}`
    : `${button("cancel", "", "Cancel", "w")}${button("save", "", editor.saving ? "Saving…" : "Save", "d", editor.saving || editor.conflict ? "disabled" : "")}`;
  return `<div class="editor" ${editor.picker ? "inert" : ""}><div class="row bar"><h1>Settings</h1><div class="group">${actions}</div></div>${settingsTabs("house")}
    ${editor.conflict ? `<div class="card warn" role="alert"><div><strong>Someone else changed the house pages</strong><div class="q">Your changes can’t be saved over theirs. Load the newer version and make them again.</div></div>${button("reload", "", "Load the newer version")}</div>` : ""}
    ${editor.problem ? `<div class="card warn" role="alert"><strong>${esc(editor.problem)}</strong></div>` : ""}
    ${problems.map(({ problem, index }) => `<div class="card warn"><div><strong>${esc(problemTitle(problem))}</strong><div class="q">${problem.reason === "disabled" ? "It’s hidden until it’s turned on again, or you choose another." : "It was removed from Home Assistant. It’s hidden until you choose."}</div></div><div class="group">${button("fix", "", "Choose another", "", `data-value="${index}"`)}${button("drop", "", "Remove", "ghost", `data-value="${index}"`)}</div></div>`).join("")}
    <div class="two">${sectionList(draft, ui)}<section class="card">${details(hass, draft, ui)}</section></div></div>${editor.picker ? picker(hass, ui) : ""}`;
}
