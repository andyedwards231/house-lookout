// House Lookout: the pages, as markup. Everything that comes from an entity goes through esc().
import { readingsOf, shownRoom, trends } from "./rooms.js";
import { BACK, dayBill, tariff, usingNow, wait, whereItWent } from "./energy.js";
import {
  DASH, arrange, atHome, carView, cash, clock, controlView, costView, dayName, decimal, degrees, esc, familyClock, forecast, hasAny, homeCount, heatWords, hourMarks, inMain, lightsOn, lowBattery,
  emptyTabs, longDate, meterDays, money, num, offline, personLine, percent, personTile, priceBars, priceSlots, priceText, rateNow, rateText, rateTone, hasLimits, readPerson, roomView,
  short, shownSections, startOfDay, stateOf, statusItems, tapView, useHome, volume, waterStatus, waterWeek, watts, weatherLine, weekdayName,
} from "./logic.js";

const PATHS = {
  menu: '<path d="M4 6h16M4 12h16M4 18h16"/>', edit: '<path d="M4 20h4L19 9l-4-4L4 16v4ZM13 7l4 4"/>', plus: '<path d="M12 5v14M5 12h14"/>',
  up: '<path d="m6 15 6-6 6 6"/>', down: '<path d="m6 9 6 6 6-6"/>', left: '<path d="m15 6-6 6 6 6"/>', right: '<path d="m9 6 6 6-6 6"/>', close: '<path d="M6 6l12 12M18 6 6 18"/>',
  home: '<path d="m3 11 9-8 9 8M5 10v10h5v-6h4v6h5V10"/>', rooms: '<path d="M4 20V4h10v16M14 8h6v12M2 20h20M10 12v.01"/>',
  energy: '<path d="M13 2 4 14h7l-1 8 9-12h-7l1-8Z"/>', map: '<path d="M19 10c0 5-7 11-7 11S5 15 5 10a7 7 0 1 1 14 0Z"/><circle cx="12" cy="10" r="2.4"/>',
  lookout: '<path d="M12 3 5 6v5c0 4.600 2.900 8.300 7 10 4.100-1.700 7-5.400 7-10V6l-7-3Z"/>',
};
export const icon = (name) => `<svg class="i" viewBox="0 0 24 24" aria-hidden="true">${PATHS[name]}</svg>`;
export const TABS = [["home", "Home"], ["rooms", "Rooms"], ["energy", "Energy and water"], ["map", "Family map"], ["lookout", "Lookout"]];

/* ---------- Top of every page ---------- */

/** The pages worth showing: one with nothing on it is left out, and Lookout always stays. */
export const shownTabs = (context) => (context.layout ? TABS.filter(([key]) => key === "lookout" || !emptyTabs(context.layout).has(key)) : TABS);

export function top(context) {
  const { hass, layout, ui, now, zone, admin, guard } = context;
  const mode = guard?.live && guard.data.tablet && guard.data.mode !== "off" ? `${guard.data.mode === "night" ? "Night" : "Away"} is on` : null;
  return `<header class="top">
    ${ui.menu ? `<button class="round menu" data-do="sidebar" aria-label="Open the sidebar">${icon("menu")}</button>` : ""}
    <div class="clock" role="timer" aria-label="Time">${clock(now, zone).replace(/(?<=\d)[^\d:.]+$/, (half) => `<small>${half}</small>`)}</div>
    <div class="today"><div class="date">${longDate(now, zone)}</div>${mode ? `<div class="q">${mode}</div>` : layout?.slots.weather ? `<div class="q">${esc(weatherLine(stateOf(hass, layout.slots.weather)))}</div>` : ""}</div>
    <nav class="seg" aria-label="Pages">${shownTabs(context).map(([key, name]) => `<button data-do="tab" data-value="${key}" aria-pressed="${key === ui.tab}">${icon(key)}<span>${name}</span></button>`).join("")}</nav>
    ${admin && layout ? `<button class="round" data-do="edit" aria-label="Settings${ui.problems ? `, ${ui.problems} to fix` : ""}">${icon("edit")}${ui.problems ? '<i class="badge"></i>' : ""}</button>` : ""}
  </header>`;
}

/** The three parts of Settings, at the top of each. */
export const settingsTabs = (now, layout = true) => `<nav class="sets" aria-label="Settings">${[["house", "House pages"], ["tablets", "Wall tablets"], ["lookout", "Lookout"]].filter(([key]) => key !== "house" || layout).map(([key, name]) => `<button type="button" data-do="settings" data-value="${key}" ${key === now ? 'aria-current="page"' : ""}>${name}</button>`).join("")}</nav>`;

/* ---------- Household ---------- */

const BOLT = '<svg viewBox="0 0 12 12" aria-hidden="true"><path d="M7 0 2 7h3l-1 5 6-7H6.5Z"/></svg>';

/** A face, with the phone's battery around it unless that is shown some other way. */
function avatar(person, ui, ring = true) {
  const around = 2 * Math.PI * 30;
  const { battery } = person;
  const picture = person.pictures.find((url) => !ui.badPictures.has(url));
  const label = `${person.name}${battery === null ? "" : `, phone ${battery}%${person.charging ? ", charging" : ""}`}`;
  return `<span class="av" role="img" aria-label="${esc(label)}"><b><svg viewBox="0 0 64 64" aria-hidden="true"><text x="32" y="40.5">${esc(person.initial)}</text></svg></b>${picture ? `<img src="${esc(picture)}" alt="" referrerpolicy="no-referrer" decoding="async">` : ""}${!ring ? "" : `<svg viewBox="0 0 64 64" aria-hidden="true">${battery === null ? "" : `<circle cx="32" cy="32" r="30" stroke="var(--line)"/><circle cx="32" cy="32" r="30" stroke="${battery <= 20 ? "var(--heat)" : "var(--teal)"}" stroke-dasharray="${((around * battery) / 100).toFixed(1)} ${around.toFixed(1)}" stroke-linecap="round"/>`}</svg>${person.charging ? `<u>${BOLT}</u>` : ""}`}</span>`;
}

export const everyone = ({ hass, layout, now }) => layout.people.map((person) => readPerson(hass, person, layout.places, now));

/** One person, always in the same spot. The colour says whether they're home or driving. */
function tile(person, { layout, ui, now, zone }) {
  const [first, second] = personTile(person, now, zone);
  const look = person.kind === "driving" ? "drives" : atHome(person, layout.places) ? "in" : ["stale", "missing"].includes(person.kind) ? "unsure" : "";
  const charge = lowBattery(person) ? `<em class="low">${person.battery}%</em>` : person.charging ? `<em>${BOLT}</em>` : "";
  return `<li class="${look}" title="${esc(`${person.name}, ${personLine(person, now, zone)}`)}"><span class="pic">${avatar(person, ui, false)}${charge}</span><div><b>${esc(person.name)}</b><p><span>${esc(first)}</span>${second ? `<span>${esc(second)}</span>` : ""}</p></div><button class="go" data-do="person" data-value="${esc(person.id)}" aria-label="${esc(`Show ${person.name} on the map`)}"></button></li>`;
}

export function household(context) {
  const people = everyone(context);
  return `<section class="card household"><div class="row"><h2>Household</h2><span class="q sm">${people.length ? homeCount(people, context.layout.places) : ""}</span></div>
    <ul class="people ${people.length > 8 ? "full" : people.length > 3 ? "" : "few"}">${people.map((person) => tile(person, context)).join("")}</ul></section>`;
}

/** A place’s name, curved along the rim. Names in the lower half are turned to read from left to right. */
function rimName({ key, name, middle, width, count }, index) {
  const low = middle > 95 && middle < 265;
  const radius = low ? 149 : 140;
  const at = (angle) => `${(160 + radius * Math.sin((angle * Math.PI) / 180)).toFixed(1)} ${(160 - radius * Math.cos((angle * Math.PI) / 180)).toFixed(1)}`;
  const [from, to] = low ? [middle + width / 2, middle - width / 2] : [middle - width / 2, middle + width / 2];
  const most = Math.floor(((width * Math.PI) / 180) * (radius / 7.4)) - 1;
  const letters = Array.from(name);
  const edge = ((middle + width / 2) * Math.PI) / 180;
  const line = [133, 160].map((r) => [160 + r * Math.sin(edge), 160 - r * Math.cos(edge)].map((each) => each.toFixed(1)));
  return `<line x1="${line[0][0]}" y1="${line[0][1]}" x2="${line[1][0]}" y2="${line[1][1]}"/><path id="rim${index}" d="M${at(from)}A${radius} ${radius} 0 0 ${low ? 0 : 1} ${at(to)}"/><text class="${count ? "here" : ""}" data-spot="${esc(key)}"><textPath href="#rim${index}" startOffset="50%">${esc(letters.length > most ? `${letters.slice(0, most - 1).join("").trim()}…` : name)}</textPath></text>`;
}

function clockCard(context) {
  const { layout, ui, now, zone } = context;
  const people = everyone(context);
  const { spots, hands } = ui.clock ?? familyClock(null, people, layout.places);
  return `<section class="card household family"><h2>Household</h2><div class="dial-room"><div class="dial"><svg viewBox="0 0 320 320" aria-hidden="true"><circle class="rim" cx="160" cy="160" r="160"/><circle class="middle" cx="160" cy="160" r="133"/>${spots.map(rimName).join("")}</svg>
    ${people.map((person) => {
      const hand = hands[person.id];
      return `<div class="hand ${["stale", "missing"].includes(person.kind) ? "stale" : ""}" style="--a:${hand.angle}deg;--reach:${hand.reach};--size:${hand.face};z-index:${hand.reach < 25 ? 2 : 1}"><button data-do="person" data-value="${esc(person.id)}" aria-label="${esc(`${person.name}, ${personLine(person, now, zone)}. Show on the map`)}">${avatar(person, ui)}</button></div>`;
    }).join("")}<i class="pin"></i></div></div><p class="who q sm">Tap a face to see them on the map</p></section>`;
}

/* ---------- Charts ---------- */

function hours(marks) {
  return `<div class="hours q">${marks.map(({ at, label }) => `<span class="${at < 0.05 ? "start" : at > 0.93 ? "end" : ""}" style="left:${(at * 100).toFixed(2)}%">${label}</span>`).join("")}</div>`;
}

function priceChart({ layout, now, zone }, slots) {
  const chart = priceBars(slots, now, layout.rate_limits);
  if (!chart) return '<div class="none q">No prices yet</div>';
  const waiting = (chart.end - chart.until) / (chart.end - chart.start);
  return `<div class="bars" role="img" aria-label="Electricity price for the next 24 hours, from ${priceText(Math.min(...slots.map((s) => s.price)))} to ${priceText(Math.max(...slots.map((s) => s.price)))}">
    ${chart.bars.map((bar) => `<i class="${bar.tone}" style="left:${bar.left.toFixed(3)}%;width:${bar.width.toFixed(3)}%;top:${bar.top.toFixed(2)}%;height:${bar.height.toFixed(2)}%"></i>`).join("")}
    ${waiting > 0.2 ? `<span class="later q" style="width:${(waiting * 100).toFixed(1)}%">Later prices aren’t out yet</span>` : ""}</div>${hours(hourMarks(chart.start, chart.end, zone))}`;
}

function heatChart(data, zone, height) {
  if (!data) return '<div class="none q">No forecast right now</div>';
  const y = (value) => ((data.high - value) / (data.high - data.low)) * 100;
  const x = (time) => ((time - data.start) / (data.end - data.start)) * 1000;
  const line = (key) => data.points.filter((p) => p[key] !== null).map((p, i) => `${i ? "L" : "M"}${x(p.time).toFixed(1)} ${y(p[key]).toFixed(2)}`).join("");
  const last = data.points.at(-1);
  const px = (value) => (y(value) / 100) * height;
  const labels = [`<span class="lab hall" style="left:0;top:${Math.max(-6, px(data.points[0].inside) - 24).toFixed(0)}px">Inside</span>`];
  let target = null;
  if (last.target !== null) {
    target = px(last.target) + 4;
    labels.push(`<span class="lab" style="right:0;top:${target.toFixed(0)}px">Target ${degrees(last.target)}</span>`);
  }
  if (last.outside !== null) {
    let place = px(last.outside) - 24;
    if (target !== null && Math.abs(place - target) < 18) place = px(last.outside) + 4;
    if (target !== null && Math.abs(place - target) < 18) place = target + 18;
    labels.push(`<span class="lab" style="right:0;top:${place.toFixed(0)}px">Outside</span>`);
  }
  const heat = (data.heat ?? []).map(({ start, end }) => {
    const [left, width] = [x(start).toFixed(1), Math.max(3, x(end) - x(start)).toFixed(1)];
    return `<rect class="warmth" x="${left}" y="0" width="${width}" height="100"/><rect class="warmth edge" x="${left}" y="97" width="${width}" height="3"/>`;
  }).join("");
  const times = (data.heat ?? []).map(({ start, end }) => `${clock(start, zone)} to ${clock(end, zone)}`).join(", ");
  return `<div class="plot" style="height:${height}px"><svg viewBox="0 0 1000 100" preserveAspectRatio="none" role="img" aria-label="Temperature forecast for inside, the target and outside${times ? `. Heating expected ${times}` : ""}">${heat}
    <path d="${line("target")}" class="target"/><path d="${line("outside")}" class="outside"/><path d="${line("inside")}" class="hall"/></svg>${labels.join("")}</div>${hours(hourMarks(data.start, data.end, zone))}`;
}

function heating({ hass, layout, now, zone }, height) {
  const data = forecast(stateOf(hass, layout.slots.forecast), now, zone);
  const climate = stateOf(hass, layout.slots.climate);
  const inside = (offline(climate) ? null : num(climate.attributes.current_temperature)) ?? data?.points[0].inside ?? null;
  const overnight = data && data.overnight !== null ? `about ${degrees(data.overnight)} overnight` : "";
  const planned = heatWords(data, now, zone);
  // Small screens leave out what is between <s> and </s>.
  const note = !data ? "" : planned ? `${planned}${overnight && `<s>, ${overnight}</s>`}` : `<s>Inside ${degrees(inside)} now${overnight && ", "}</s>${overnight}`;
  return { note, chart: heatChart(data, zone, height) };
}

/* ---------- Home ---------- */

function statBlock({ key, label, value, tone, tap }, hass, ui) {
  const now = ui.pending[`tap:${key}`]?.say ?? value;
  const words = `<small>${label}</small><b title="${esc(now)}">${esc(now)}</b>`;
  if (!tap) return `<div class="stat ${tone}">${words}</div>`;
  const on = Boolean(tapView(hass, tap)?.on);
  return `<button class="stat taps ${tone}" role="switch" aria-checked="${on}" aria-label="${esc(`${label}: ${now}`)}" data-do="tap" data-value="${key}"><span>${words}</span><i class="${on ? "on" : ""}" aria-hidden="true"></i></button>`;
}

function status({ hass, layout, ui, now }, slots) {
  const items = statusItems(hass, layout.slots, slots, now, ui.usage?.level, layout.rate_limits);
  return !items.length ? "" : `<div class="stats" style="--count:${items.length}">${items.map((item) => statBlock(item, hass, ui)).join("")}</div>`;
}

function rooms({ hass, layout }) {
  const count = layout.rooms.length;
  return `<div class="tiles" data-many="${count > 9}" style="--across:${count > 9 ? 4 : count > 4 ? 3 : 2}">${layout.rooms.map((each) => {
    const room = roomView(hass, each);
    return `<button class="rt ${room.lit ? "lit" : ""}" data-do="room" data-value="${esc(room.id)}"><span class="n">${esc(room.name)}</span><span class="t">${degrees(room.temperature)}</span><span class="s ${room.lit ? "on" : ""}">${esc(room.say)}</span></button>`;
  }).join("")}</div>`;
}

const PRICES = ["rate", "rates_today", "rates_tomorrow"];
const rate = ({ hass, layout, now }, slots) => esc(rateText(stateOf(hass, layout.slots.rate), slots, now) ?? DASH);
const tint = ({ hass, layout, now }, slots) => rateTone(rateNow(stateOf(hass, layout.slots.rate), slots, now), layout.rate_limits);

function energy(context, slots) {
  const { hass, layout } = context;
  const costs = [["cost_electricity", "Electricity"], ["cost_gas", "Gas"]].filter(([key]) => layout.slots[key]);
  return `<section class="card energy"><h2>Energy today</h2><div class="kv">${costs.map(([key, name]) => `<div><b>${esc(costView(stateOf(hass, layout.slots[key])).brief)}</b>${name}</div>`).join("")}${hasAny(layout, ...PRICES) ? `<div><b class="${tint(context, slots)}">${rate(context, slots)}</b>Rate now</div>` : ""}</div>${hasAny(layout, "rates_today", "rates_tomorrow") ? priceChart(context, slots) : ""}</section>`;
}

function weekBars(week, unit) {
  const most = Math.max(...week.days.map((day) => day.value ?? 0), 0.001);
  return `<div class="wk">${week.days.map((day) => `<div class="${day.today ? "now" : ""}" title="${day.label}${day.future ? "" : `: ${volume(day.value, esc(unit))}`}"><span class="col">${day.value === null ? (day.future ? "" : `<em>${DASH}</em>`) : `<i style="height:${((day.value / most) * 100).toFixed(1)}%"></i>`}</span><span>${day.label[0]}<s>${day.label.slice(1)}</s></span></div>`).join("")}</div>`;
}

function camera({ hass, layout, ui }, reading) {
  const state = stateOf(hass, layout.slots.water_camera);
  const words = offline(state) ? "Camera offline" : ui.camera?.failed ? "No picture" : "Loading";
  return `<div class="camera">${ui.camera?.url && !offline(state) ? `<img src="${esc(ui.camera.url)}" alt="Water meter">` : `<span>${words}</span>`}${reading ? `<b>${reading}</b>` : ""}</div>`;
}

const waterOf = ({ hass, layout, ui, now, zone }) => {
  const state = waterStatus(hass, layout.slots, now, zone);
  return { state, week: waterWeek(ui.water, state.value, now, zone) };
};

function water(context) {
  const { layout } = context;
  const meter = layout.slots.water_meter;
  const { state, week } = waterOf(context);
  return `<section class="card water"><div class="row"><h2>Water</h2><span class="sm ${state.warn ? "bad" : "q"}">${esc(state.short)}</span></div>
    ${meter ? `<div class="kv"><div><b>${volume(week.today, esc(state.unit))}</b>Today</div><div><b>${volume(week.week, esc(state.unit))}</b>This week</div></div>` : ""}
    <div class="pair ${meter && layout.slots.water_camera ? "" : "single"}">${meter ? weekBars(week, state.unit) : ""}${layout.slots.water_camera ? camera(context, state.value === null ? "" : decimal(state.value, 2)) : ""}</div></section>`;
}

function cars({ hass, layout }) {
  return `<section class="card cars"><h2>Cars</h2>${layout.cars.map((each) => {
    const car = carView(hass, each);
    return `<div class="car"><strong>${esc(car.name)}</strong><div class="bat"><i class="${car.battery !== null && car.battery <= 20 ? "low" : ""}" style="width:${Math.max(0, Math.min(100, car.battery ?? 0))}%"></i></div>${car.offline ? '<span class="q">Offline</span>' : `<strong>${percent(car.battery)}</strong>${car.range === null ? "" : `<span class="q">${car.range}</span>`}`}</div>`;
  }).join("")}</section>`;
}

/** What a page says before anything has been chosen for it. */
function nothing({ admin }, words) {
  return `<div class="card fill"><p class="q">${words}</p>${admin ? '<div class="group"><button class="pill d" data-do="edit">Choose what to show</button></div>' : '<p class="q sm">An administrator can choose what to show.</p>'}</div>`;
}

function home(context) {
  const { layout } = context;
  if (!shownSections(layout).length) return nothing(context, layout.sections.some((each) => each.visible) ? "Nothing has been chosen for this page yet." : "Every section of this page is hidden.");
  const slots = pricesFor(context);
  const cards = {
    household: () => (layout.household === "clock" ? clockCard(context) : household(context)), rooms: () => rooms(context), energy: () => energy(context, slots), water: () => water(context), cars: () => cars(context),
    forecast: () => { const { note, chart } = heating(context, 128); return `<section class="card forecast"><div class="row"><h2>Heating forecast</h2><span class="q sm">${note}</span></div>${chart}</section>`; },
  };
  const { status: place, left, middle, right } = arrange(shownSections(layout));
  const column = (name, keys) => (keys.length ? `<div class="column ${name}">${keys.map((key) => cards[key]()).join("")}</div>` : "");
  const columns = [["side", left], ["middle", middle], ["side", right]].filter(([, keys]) => keys.length);
  const strip = place ? status(context, slots) : "";
  return `${place === "top" ? strip : ""}<div class="columns" style="--columns:${columns.map(([name]) => (name === "side" && middle.length ? "var(--side)" : "minmax(0,1fr)")).join(" ")}">${column("side", left)}${column("middle", middle)}${column("side", right)}</div>${place === "bottom" ? strip : ""}`;
}

export const pricesFor = ({ hass, layout, now }) => priceSlots([stateOf(hass, layout.slots.rates_today), stateOf(hass, layout.slots.rates_tomorrow)], now);

/* ---------- Rooms ---------- */

export const controlKey = (room, control) => `${room.id}/${control.id}`;

function control(each, room, { hass, ui, now, zone }) {
  const view = controlView(hass, each, now, zone);
  const key = controlKey(room, each);
  const pending = ui.pending[key];
  const id = `c-${esc(key.replace("/", "-"))}`;
  const lit = view.light && view.on;
  const stopped = !ui.connected;
  const name = `<span class="what" id="${id}">${esc(view.name)}<small>${pending ? esc(pending.say) : esc(view.sub)}</small></span>`;
  if (view.offline) return `<div class="c off">${name}</div>`;
  if (view.kind === "target") {
    const value = pending?.value ?? view.value;
    const step = (by, sign, word, limit) => `<button data-do="step" data-value="${esc(key)}" data-by="${by}" aria-label="${word} ${esc(view.name)}" ${stopped || value === null || limit ? "disabled" : ""}>${sign}</button>`;
    return `<div class="c ${pending ? "busy" : ""}">${name}<span class="pm">${step(-1, "−", "Lower", value <= view.min)}<b aria-live="polite">${esc(view.show(value))}</b>${step(1, "+", "Raise", value >= view.max)}</span></div>`;
  }
  if (view.kind === "slider") {
    const value = pending?.value ?? view.level;
    return `<div class="c ${lit ? "lit" : ""} ${pending && !pending.drag ? "busy" : ""}">${name}<input class="sl" type="range" min="0" max="100" step="1" value="${value}" style="--at:${value}%" data-slide="${esc(key)}" aria-labelledby="${id}" aria-valuetext="${value > 0 ? percent(value) : "Off"}" ${stopped ? "disabled" : ""}></div>`;
  }
  return `<button class="c ${view.on ? "on" : ""} ${lit ? "lit" : ""} ${pending ? "busy" : ""}" role="switch" aria-checked="${view.on}" data-do="toggle" data-value="${esc(key)}" ${stopped ? "disabled" : ""}>${name}<span class="sw"><i></i></span></button>`;
}

function roomsPage(context) {
  const { hass, layout, ui } = context;
  if (emptyTabs(layout).has("rooms")) return nothing(context, "No rooms have been set up yet.");
  const room = shownRoom(layout, ui);
  const view = roomView(hass, room);
  const lights = lightsOn(hass, layout.rooms).length;
  const heated = layout.slots.climate && layout.slots.forecast && room.controls.some((each) => each.entity === layout.slots.climate);
  return `<div class="split"><div class="side-list"><div class="list" role="group" aria-label="Rooms">${layout.rooms.map((each) => {
    const item = roomView(hass, each);
    return `<button class="${each === room ? "sel" : ""}" aria-pressed="${each === room}" data-do="room" data-value="${esc(each.id)}"><span>${esc(each.name)}</span><small>${item.hasSensor ? degrees(item.temperature) : ""}</small></button>`;
  }).join("")}</div><button class="act dark" data-do="lights_off" ${lights && ui.connected && !ui.lightsBusy ? "" : "disabled"}>${ui.lightsBusy ? "Turning off…" : "All lights off"}</button></div>
  <section class="card room">${readingsOf(room).length ? `<div class="row"><h2>${esc(room.name)}</h2><span class="q sm">${room.humidity ? "" : esc(view.air)}</span></div>${trends(room, context)}` : `<div class="row end"><div><h2>${esc(room.name)}</h2><div class="huge">${degrees(view.temperature)}</div></div><span class="q air">${esc(view.air)}</span></div>`}
    <div class="cg ${room.controls.length > 6 ? "tight" : ""}" style="--rows:${Math.max(1, Math.ceil(room.controls.length / 2))}">${room.controls.map((each) => control(each, room, context)).join("") || '<p class="q">Nothing to switch in this room.</p>'}</div>
    ${heated ? `<div class="next"><h2>Heating forecast, next 24 hours</h2>${heating(context, 84).chart}</div>` : ""}</section></div>`;
}

/* ---------- Energy and water ---------- */

const TINT = { electricity: "c-elec", gas: "c-gas", water: "c-water", device: "c-dev", rest: "c-rest", standing: "c-stand" };
const SIDES = { electricity: "Electricity", gas: "Gas", water: "Water" };
const litres = (value, unit) => (value !== null && unit === "m³" ? `${Math.round(value * 1000)} litres` : volume(value, esc(unit)));
const amountOf = ({ key, used, unit }) => (key === "water" ? litres(used, unit) : used === null ? "" : `${short(used, 1)} ${esc(unit)}`);

/** The days that can be looked at, today first, each with what it cost. */
function billsOf(context) {
  const { layout, ui, now, zone } = context;
  const today = startOfDay(now, zone);
  const recorded = ui.days?.[0]?.start === today ? ui.days : [];
  const days = Array.from({ length: BACK + 1 }, (_, back) => ({ back, start: startOfDay(now, zone, -back), end: startOfDay(now, zone, 1 - back), value: null }));
  if (layout.slots.water_meter) meterDays(days.slice(0, 7), ui.water, waterStatus(context.hass, layout.slots, now, zone).value, now);
  return days.map((day) => ({ ...day, record: recorded[day.back], ...dayBill(recorded[day.back], day.back, day.value, context) }));
}

function weekChart(bills, chosen, { now, zone }) {
  const costed = bills.some((day) => day.sides.some((side) => side.costed));
  // With no costs at all, show how much of the first thing was used.
  const parts = (day) => (costed ? day.sides.filter((side) => side.costed).map((side) => [side.key, side.cost]) : day.sides.slice(0, 1).map((side) => [side.key, side.used]));
  const whole = (day) => { const known = parts(day).filter(([, value]) => value !== null); return known.length ? known.reduce((sum, [, value]) => sum + value, 0) : null; };
  const most = Math.max(...bills.map((day) => parts(day).reduce((sum, [, value]) => sum + Math.max(0, value ?? 0), 0)), 0.001);
  const say = (day) => { const value = whole(day); return value === null ? DASH : costed ? `${cash(value)}${day.missing.length ? "+" : ""}` : day.sides[0].key === "water" && day.sides[0].unit === "m³" ? `${Math.round(value * 1000)} L` : short(value, 1); };
  return `<div class="wkb" role="group" aria-label="Choose a day">${[...bills].reverse().map((day) => `<button class="${day.missing.length ? "partial" : ""}" data-do="back" data-value="${day.back}" aria-pressed="${day.back === chosen}" aria-label="${dayName(day.start, now, zone)}, ${say(day) === DASH ? "no record" : `${day.missing.length ? "at least " : ""}${say(day).replace("+", "")}`}" title="${esc([dayName(day.start, now, zone), ...day.sides.map((side) => `${SIDES[side.key]} ${[side.costed ? cash(side.cost) : "", side.key === "water" ? (side.used === null ? "" : litres(side.used, side.unit)) : amountOf(side)].filter(Boolean).join(", ") || DASH}`)].join("\n"))}">
    <b>${say(day)}</b><span class="stk">${parts(day).filter(([, value]) => value > 0).reverse().map(([key, value]) => `<i class="${TINT[key]}" style="height:${((value / most) * 100).toFixed(1)}%"></i>`).join("")}</span><span class="wd">${day.back ? weekdayName(day.start, zone) : "Today"}</span></button>`).join("")}</div>`;
}

/** One thick bar of where the electricity money went. A name that doesn't fit its part goes underneath. */
function wentBar(parts, shape) {
  const width = { phone: 320, mid: 540, "tall-screen": 700 }[String(shape ?? "").split(" ").find((each) => ["phone", "mid", "tall-screen"].includes(each))] ?? 700;
  const fits = (part) => part.share * width > `${part.name} ${cash(part.cost)}`.length * 8.6 + 24;
  const small = parts.filter((part) => !fits(part));
  return `<div class="went">${parts.map((part) => `<div class="${TINT[part.kind]}" style="flex:${part.share.toFixed(4)}" title="${esc(`${part.name}, ${cash(part.cost)}`)}">${fits(part) ? `<span>${esc(part.name)}</span><b>${cash(part.cost)}</b>` : ""}</div>`).join("")}</div>${small.length ? `<div class="legend">${small.map((part) => `<span><i class="${TINT[part.kind]}"></i>${esc(part.name)} <b>${cash(part.cost)}</b></span>`).join("")}</div>` : ""}`;
}

function billCard(context, prices) {
  const { layout, ui, now, zone, shape } = context;
  const bills = billsOf(context);
  const back = Math.min(ui.back ?? 0, BACK);
  const bill = bills[back];
  if (!bill.sides.length) return "";
  const costed = bill.sides.some((side) => side.costed);
  const week = bills.slice(back > 6 ? 7 : 0, back > 6 ? 14 : 7);
  const all = week.every((day) => day.total !== null && !day.missing.length) ? cash(week.reduce((sum, day) => sum + day.total, 0)) : null;
  const meter = waterStatus(context.hass, layout.slots, now, zone);
  const nav = (by, sign, words, off) => `<button class="ico" data-do="back" data-value="${back + by}" data-key="back:${by}" aria-label="${words}" ${off ? "disabled" : ""}>${icon(sign)}</button>`;
  const side = (each) => {
    const amount = amountOf(each);
    const warn = each.key === "water" && !back && meter.warn;
    const note = warn ? `<span class="bad sm">${esc(meter.short)}</span>` : each.costed ? `<span class="q sm">${amount || "&nbsp;"}</span>` : `<span class="q sm">${each.key === "water" && !back && meter.flow > 0 ? "Running now" : back ? "Used" : "So far"}</span>`;
    return `<div class="side-sum ${TINT[each.key]}"><span class="q sm">${SIDES[each.key]}</span><b class="big">${each.costed ? cash(each.cost) : amount.replace(" litres", " L") || DASH}</b>${note}</div>`;
  };
  const electricity = bill.sides.find((each) => each.key === "electricity");
  const parts = whereItWent(bill.record, electricity?.cost ?? null, context);
  const cheap = prices.simple && bill.record?.cheap;
  const saving = cheap ? `<span class="free">${percent(cheap.share * 100)} at the cheap price, saving ${cash(cheap.saved)}</span>` : "";
  const missing = bill.missing.length ? `<p class="sm bad">Without ${bill.missing.map((key) => SIDES[key].toLowerCase()).join(" or ")}, which has no reading${back ? " for this day" : " yet"}.</p>` : "";
  const waiting = ui.days === null || ui.days === undefined;
  return `<section class="card bill"><div class="row"><h2>${costed ? (back ? "Cost for the day" : "Cost so far today") : back ? "Used that day" : "Used so far today"}</h2><div class="which">${nav(1, "left", "The day before", back >= BACK)}<strong aria-live="polite">${dayName(bill.start, now, zone)}</strong>${nav(-1, "right", "The day after", !back)}</div></div>
    <div class="sums" style="--sides:${bill.sides.length}">${costed ? `<div class="hero">${cash(bill.total)}</div>` : ""}${bill.sides.map(side).join("")}</div>${missing}
    ${parts.length ? `<div class="row wraps"><h2>Where the electricity went</h2>${saving}</div>${wentBar(parts, shape)}` : saving ? `<div class="row wraps">${saving}</div>` : ""}
    <div class="row wraps"><h2>${back > 6 ? "The week before" : "Last 7 days"}${all ? `, ${all}` : ""}</h2>${waiting ? '<span class="q sm" role="status">Reading past days…</span>' : costed && bill.sides.filter((each) => each.costed).length > 1 ? `<div class="legend">${bill.sides.filter((each) => each.costed).map(({ key }) => `<span><i class="${TINT[key]}"></i>${SIDES[key]}</span>`).join("")}</div>` : ""}</div>${weekChart(week, back, context)}</section>`;
}

function usingCard(context, prices, price) {
  const { hass, layout, ui, admin } = context;
  if (!layout.slots.demand && !layout.devices?.length) return "";
  const { total, rows, silent } = usingNow(context);
  const hour = total !== null && price !== null ? `<span class="q">${money((total / 1000) * price)} an hour</span>` : "";
  // A lot of power at the cheap price is the car charging as planned, not something to look into.
  const hot = Boolean(ui.usage?.level) && !prices.cheap;
  const empty = layout.devices?.length ? "Nothing with a power sensor is on." : admin ? "Add your devices in Settings, House pages, Energy, to see what is using it." : "";
  return `<section class="card using ${hot ? "heavy" : ""}"><div class="row"><h2>Using now</h2><span class="now-sum"><b>${watts(total)}</b>${hour}</span></div>${rows.length ? `<div class="draws">${rows.map((row) => `<div class="${row.rest ? "unseen" : ""}"><i style="width:${(row.share * 100).toFixed(1)}%"></i><span>${esc(row.name)}</span><b>${watts(row.watts)}</b></div>`).join("")}</div>` : empty ? `<div class="none q">${empty}</div>` : ""}${silent.length ? `<p class="q sm">Not reporting: ${esc(silent.join(", "))}</p>` : ""}</section>`;
}

function tariffCard(context, prices) {
  const { hass, layout, now, zone } = context;
  if (!hasAny(layout, ...PRICES)) return "";
  const { runs, slots, simple, low, next, cheap } = prices;
  const when = next && !(simple && next.start <= now) ? `<div class="ahead"><h2>${simple ? "" : "Cheapest, "}${priceText(next.price)} ${simple ? "from" : "at"} ${clock(next.start, zone)}, in</h2><b class="big">${wait(next.start - now)}</b></div>` : !simple && cheap ? `<div class="ahead"><h2>Cheapest now, for</h2><b class="big">${wait(runs[0].end - now)}</b></div>` : "";
  const end = now + 24 * 3_600_000;
  const until = runs.at(-1)?.end ?? now;
  const shade = (price) => (hasLimits(layout.rate_limits) ? { cheap: "low", red: "high" }[rateTone(price, layout.rate_limits)] ?? "" : price === low && prices.varies ? "low" : "");
  const band = !hasAny(layout, "rates_today", "rates_tomorrow") ? "" : !simple || !runs.length ? priceChart(context, slots) : `<div class="band" role="img" aria-label="${esc(runs.map((run) => `${priceText(run.price)} until ${clock(run.end, zone)}`).join(", "))}">${runs.map((run) => `<i class="${shade(run.price)}" style="flex:${(run.end - run.start) / 60_000}" title="${clock(run.start, zone)} to ${clock(run.end, zone)}, ${priceText(run.price)}"></i>`).join("")}${end - until > 60_000 ? `<span class="q sm" style="flex:${(end - until) / 60_000}">${end - until > 5 * 3_600_000 ? "Later prices aren’t out yet" : ""}</span>` : ""}</div>${hours(hourMarks(now, end, zone))}`;
  return `<section class="card tariff ${simple ? "" : "many"}"><div class="row"><div><h2>Price now</h2><b class="big ${tint(context, slots)}">${rate(context, slots)}</b></div>${when}</div>${band}</section>`;
}

function energyPage(context) {
  const { hass, layout, now } = context;
  if (emptyTabs(layout).has("energy")) return nothing(context, "No energy or water readings have been chosen yet.");
  const prices = tariff([stateOf(hass, layout.slots.rates_today), stateOf(hass, layout.slots.rates_tomorrow)], now);
  const live = stateOf(hass, layout.slots.rate);
  const price = (offline(live) ? null : inMain(num(live.state) ?? NaN, live.attributes.unit_of_measurement)) ?? prices.current?.main ?? null;
  const cards = [billCard(context, prices), usingCard(context, prices, Number.isNaN(price) ? null : price), tariffCard(context, prices)].filter(Boolean);
  return `<div class="energy-page" data-cards="${cards.length}">${cards.join("")}</div>`;
}

/* ---------- Family map ---------- */

function mapPage(context) {
  const { ui, layout } = context;
  if (emptyTabs(layout).has("map")) return nothing(context, "Nobody has been added yet.");
  const spot = ui.map === "ready" && everyone(context).find((person) => person.id === ui.spot);
  // The list shows until the map is really there, so the page is never blank.
  return `<div class="map-page"><div class="map ${ui.map === "ready" ? "" : "waiting"}" data-keep="map"></div>${spot ? `<div class="spot"><p><b>${esc(spot.name)}</b><span>${esc(personLine(spot, context.now, context.zone))}</span></p><button class="pill d" data-do="tab" data-value="map">Show everyone</button></div>` : ""}${ui.map === "ready" ? "" : `<div class="instead"><div class="row"><p class="q" role="status">${ui.map === "failed" ? "The map couldn’t be opened, so here is where everyone is." : ui.map === "empty" ? "Nobody is sharing a location, so there is nothing to put on the map." : "Opening the map…"}</p>${ui.map === "failed" ? '<button class="pill d" data-do="map_again">Try again</button>' : ""}</div>${household(context)}</div>`}</div>`;
}

/* ---------- The page ---------- */

const PAGES = { home, rooms: roomsPage, energy: energyPage, map: mapPage };

export function pageView(context) {
  useHome(context.hass, context.layout);
  const { ui, layout } = context;
  if (!layout) return `<div class="page"><div class="card fill" role="status">${ui.menu ? '<button class="pill" data-do="sidebar">Open the sidebar</button>' : ""}<p class="q">${esc(ui.waiting)}</p></div></div>`;
  return `<div class="page" data-tab="${ui.tab}">${top(context)}<main class="body">${PAGES[ui.tab](context)}</main></div>`;
}

/** An alarm screen says for itself that it has lost touch. */
export function notices({ ui }, alarm = false) {
  return `${ui.connected || alarm ? "" : '<div class="lost" role="status">Lost touch with Home Assistant. These are the last readings.</div>'}${ui.message ? `<div class="toast" role="alert"><span>${esc(ui.message)}</span><button data-do="dismiss" aria-label="Close this message">${icon("close")}</button></div>` : ""}`;
}

