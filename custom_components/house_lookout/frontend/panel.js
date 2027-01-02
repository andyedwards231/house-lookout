// House Lookout: the page itself. It listens to Home Assistant, redraws when something shown changes, and handles taps.
import { BACK, UNITS, energyDays, energyIds } from "./energy.js";
import { HOUR, MINUTE, command, controlView, esc, familyClock, historyPoints, isDark, lightsOn, domainOf, nameOf, safePicture, snap, stateOf, statusItems, steady, tapView, usageLevel, USAGE_WAIT, useHome, watched, startOfDay } from "./logic.js";
import { changes, readingsOf, shownRoom, trendKey, trendRequests } from "./rooms.js";
import { FONT, STYLE } from "./style.js";
import { controlKey, everyone, notices, pageView, shownTabs, top } from "./views.js";
import { alarmStage, alarmView, announce, asideView, visiting, visitorView } from "./alarm.js";
import { Guard, Link } from "./guard.js";
import { alarmCamera, bigPicture, camerasOf, lookoutPage } from "./lookout.js";
import { Sidebar } from "./sidebar.js";
import { SETUP_STYLE, setupActions, setupView, toSettings } from "./setup.js";
import { amount, choose, copy, dropProblem, editView, follow, linkArea, move, newControl, newId, problemPath, remove, unnamed } from "./edit.js";

const DOMAIN = "house_lookout";
const ELEMENT = "house-lookout-page";
const ANSWER_TIME = 8000;
const WATER_EVERY = 5 * MINUTE;
const PICTURE_RETRY = 15 * MINUTE;

/** Change the page to match new markup, keeping focus, scrolling and touches alive. */
export function morph(from, to) {
  const [old, fresh] = [[...from.childNodes], [...to.childNodes]];
  fresh.forEach((node, i) => {
    const current = old[i];
    if (!current) { from.append(node); return; }
    if (current.nodeType !== node.nodeType || current.nodeName !== node.nodeName || current.dataset?.keep !== node.dataset?.keep) { current.replaceWith(node); return; }
    if (node.nodeType !== 1) {
      if (current.data !== node.data) current.data = node.data;
      return;
    }
    for (const { name } of [...current.attributes]) if (!node.hasAttribute(name)) current.removeAttribute(name);
    for (const { name, value } of node.attributes) if (current.getAttribute(name) !== value) current.setAttribute(name, value);
    if (current.dataset.keep) return; // Something else draws inside this one.
    morph(current, node);
    if (current.nodeName === "INPUT") {
      if (current.type === "checkbox") current.checked = node.checked;
      else if (!current.held && current.value !== node.value) current.value = node.value;
    } else if (current.nodeName === "SELECT" && current.value !== node.value) current.value = node.value;
  });
  old.slice(fresh.length).forEach((node) => node.remove());
}

let fontAsked = false;
function loadFont() {
  if (fontAsked || typeof FontFace === "undefined") return;
  fontAsked = true;
  const face = new FontFace(FONT, `url(${new URL("figtree.woff2", import.meta.url)})`, { weight: "300 900", display: "swap" });
  face.load().then((font) => document.fonts.add(font), () => { fontAsked = false; });
}

/** Load Home Assistant's own cards, for the map and live cameras, even when no dashboard has been opened yet. */
async function cardHelpers() {
  if (typeof window.loadCardHelpers !== "function") {
    // Only the dashboard code offers the cards. Ask Home Assistant's page loader for it.
    await customElements.whenDefined("partial-panel-resolver");
    const loader = document.createElement("partial-panel-resolver");
    await loader._getRoutes([{ component_name: "lovelace", url_path: "cards" }]).routes.cards.load();
  }
  return window.loadCardHelpers();
}
const within = (promise, time) => {
  let timer;
  return Promise.race([promise, new Promise((_, fail) => { timer = setTimeout(() => fail(new Error("Too slow")), time); })]).finally(() => clearTimeout(timer));
};

/** A fault in the security pages must not take the house pages with it, or the other way round. */
function safely(draw, instead) {
  try { return draw(); } catch (error) {
    console.error("House Lookout couldn’t draw part of the page", error);
    return instead;
  }
}
const BROKEN = '<div class="page"><div class="card fill" role="alert"><p>This page couldn’t be shown. Reload it, or restart Home Assistant if that doesn’t help.</p></div></div>';

const Base = typeof HTMLElement === "undefined" ? class {} : HTMLElement;

export class HouseLookoutPage extends Base {
  constructor() {
    super();
    this._ui = {
      tab: "home", room: null, menu: false, connected: true, waiting: "", message: null, problems: 0, badPictures: new Map(),
      pending: {}, lightsBusy: false, water: null, days: null, back: 0, usage: null, clock: null, spot: null, camera: null, trends: new Map(), point: null, map: "loading", editor: null, setup: null,
    };
    this._layout = null;
    this._watch = new Set();
    this._house = new Link(`${DOMAIN}/subscribe`, { receive: (data) => this._receive(data), back: () => { this._ui.badPictures.clear(); this._tick(); } });
    this._guard = new Guard(this, { cards: cardHelpers, within });
    this._sidebar = new Sidebar(this);
  }

  /* ----- What Home Assistant gives the page ----- */

  set hass(hass) {
    const old = this._hass;
    this._hass = hass;
    if (!hass) return;
    this._aside();
    if (this._map) this._map.hass = hass;
    this._guard.hass = hass;
    if (hass.connected !== old?.connected) this._guard.connected(hass.connected !== false);
    if (old?.connection !== hass.connection && this.isConnected) this._connect();
    if (!old || this._matters(old, hass)) this._draw();
  }

  get hass() { return this._hass; }

  set narrow(value) { this._narrow = value; this._menu(); }

  set panel(value) { this._panel = value; }

  _menu() {
    const show = Boolean(this._narrow || this._hass?.dockedSidebar === "always_hidden" || this._sidebar.hidden);
    if (show !== this._ui.menu) this._set({ menu: show });
  }

  /** Hide or show Home Assistant's sidebar, and offer the menu button while it's hidden. */
  _aside() {
    this._sidebar.update(this._hass, this._guard.view.data);
    this._menu();
  }

  /** Whether anything on the page changed. Home Assistant calls many times a second. */
  _matters(old, hass) {
    if (hass.connected !== old.connected || hass.user !== old.user || hass.config !== old.config || hass.locale !== old.locale || hass.themes?.darkMode !== old.themes?.darkMode) return true;
    if (old.states === hass.states) return false;
    for (const id of this._watch) if (old.states[id] !== hass.states[id]) return true;
    return false;
  }

  connectedCallback() {
    if (!this.shadowRoot) this._build();
    loadFont();
    this._size = new ResizeObserver(() => this._measure());
    this._size.observe(this);
    this._seen = () => { if (document.hidden) this._guard.sleep(); else this._tick(); };
    document.addEventListener("visibilitychange", this._seen);
    this._resized = () => this._measure();
    window.addEventListener("resize", this._resized);
    this._went = () => { this._sidebar.shut(this._hass); this._address(); };
    window.addEventListener("location-changed", this._went);
    this._address();
    this._slow = setTimeout(() => this._set({ waiting: "Starting up…" }), 1500);
    this._measure();
    this._aside();
    this._connect();
    this._tick();
  }

  disconnectedCallback() {
    this._size?.disconnect();
    document.removeEventListener("visibilitychange", this._seen);
    window.removeEventListener("resize", this._resized);
    window.removeEventListener("location-changed", this._went);
    for (const timer of [this._slow, this._minute, this._messageTimer, this._usageTimer, this._pointTimer]) clearTimeout(timer);
    cancelAnimationFrame(this._frame);
    this._frame = null;
    for (const key of Object.keys(this._ui.pending)) this._settle(key);
    this._closeMap();
    this._house.close();
    this._guard.close();
    this._sidebar.close();
  }

  /** A notification opens the page with ?tab=lookout. */
  _address() {
    const tab = new URLSearchParams(window.location.search).get("tab");
    if (!shownTabs({ layout: this._layout }).some(([key]) => key === tab) || (this._layout && this._ui.tab === tab)) return;
    this._do_tab({ value: tab });
  }

  _build() {
    const root = this.attachShadow({ mode: "open" });
    root.innerHTML = `<style>${STYLE}${SETUP_STYLE}</style><div class="root"><div></div><div></div><div></div><div class="heard" role="alert"></div></div>`;
    this._root = root.lastElementChild;
    [this._body, this._alarm, this._notices, this._spoken] = this._root.children;
    root.addEventListener("click", (event) => this._click(event));
    root.addEventListener("pointerdown", (event) => this._guard.hold(event));
    for (const name of ["pointerdown", "pointermove"]) root.addEventListener(name, (event) => this._point(event));
    root.addEventListener("contextmenu", (event) => { if (event.target.closest?.("[data-hold]")) event.preventDefault(); });
    root.addEventListener("input", (event) => this._input(event));
    root.addEventListener("change", (event) => this._change(event));
    root.addEventListener("keydown", (event) => this._key(event));
    for (const name of ["pointerup", "pointercancel", "focusout"]) root.addEventListener(name, (event) => this._release(event));
    // A picture that fails to load leaves the initials showing.
    root.addEventListener("error", (event) => {
      const url = event.target.nodeName === "IMG" && event.target.closest(".av") ? event.target.getAttribute("src") : null;
      const { picture } = event.target.dataset ?? {};
      if (picture) this._guard.badPicture(picture);
      if (url) { this._ui.badPictures.set(url, Date.now()); this._draw(); }
    }, true);
  }

  /** Fit the design to the screen: bigger screens scale up, smaller ones rearrange. */
  _measure() {
    const [width, height] = [this.clientWidth || window.innerWidth, window.innerHeight];
    const zoom = width >= 1280 ? Math.max(1, Math.min(2.5, width / 1280, height / 800)) : 1;
    const [w, h] = [width / zoom, height / zoom];
    const shape = w < 700 ? "phone" : w < 960 ? "mid tall-screen" : w < 1180 ? "mid" : "";
    this._shape = `${shape} ${h < 690 && w >= 960 ? "short" : ""}`.trim();
    this._root.style.setProperty("--zoom", zoom.toFixed(4));
    this._root.style.setProperty("--high", `${Math.floor(h)}px`);
    this._root.style.setProperty("--from", `${Math.max(0, Math.round(this.getBoundingClientRect().left))}px`);
    this._paint();
  }

  /* ----- The layout, live ----- */

  _connect() {
    this._house.open(this._hass?.connection);
    this._guard.open();
  }

  _receive({ layout, revision, version, problems }) {
    const meter = this._layout?.slots.water_meter;
    const first = !this._layout;
    this._layout = layout;
    const tabs = shownTabs({ layout }).map(([key]) => key);
    // With nothing chosen for the house pages, Lookout is all there is.
    if (!tabs.includes(this._ui.tab)) this._ui.tab = tabs[0];
    if (first && this._ui.tab === "map") this._openMap();
    this._watch = watched(this._hass, layout);
    this._ui.problems = problems ?? 0;
    this._ui.usage = null; // The limits or the sensor may have changed.
    const { editor } = this._ui;
    if (editor?.draft && !editor.saving && revision !== editor.revision) editor.conflict = true;
    if (meter !== layout.slots.water_meter) { this._ui.water = null; this._waterAt = 0; }
    if (this._map && this._mapPeople !== JSON.stringify(this._located())) { this._closeMap(); this._openMap(); }
    this._draw();
    this._fetch();
    this._version = version;
    this._update();
  }

  /** The tablet stays open for weeks, so load new page code by itself after an update. */
  _update() {
    const version = this._version;
    const mine = new URL(import.meta.url).pathname.split("/").at(-2);
    if (!version || !/^[0-9a-f]{12}$/.test(mine) || version === mine || this._ui.editor || this._ui.setup || alarmStage(this._guard.view.data, this._guard.view) || this._guard.view.code) return;
    try {
      if (sessionStorage.getItem(DOMAIN) === version) return; // It was tried once already.
      sessionStorage.setItem(DOMAIN, version);
    } catch { return; }
    location.reload();
  }

  /* ----- Once a minute ----- */

  _tick() {
    clearTimeout(this._minute);
    this._minute = setTimeout(() => this._tick(), MINUTE - (Date.now() % MINUTE) + 50);
    if (document.hidden) return;
    for (const [url, time] of this._ui.badPictures) if (Date.now() - time > PICTURE_RETRY) this._ui.badPictures.delete(url);
    if (this._layout) this._watch = watched(this._hass, this._layout);
    this._guard.tick();
    this._update();
    this._draw();
    this._fetch();
  }

  _shows(section) {
    if (this._ui.editor || this._ui.setup || !this._layout) return false;
    return this._ui.tab === "energy" || (this._ui.tab === "home" && this._layout.sections.some((each) => each.key === section && each.visible));
  }

  _fetch() {
    if (document.hidden || !this._hass) return;
    if (this._shows("water")) this._loadWater();
    if (this._shows("water") && this._ui.tab === "home") this._loadCamera();
    if (this._shows("energy") && this._ui.tab === "energy") this._loadDays();
    if (this._ui.tab === "rooms" && this._layout?.rooms.length && !this._ui.editor && !this._ui.setup) this._loadTrends();
  }

  /** The last 24 hours of the room that is open, every five minutes. The newest reading is added as it changes. */
  async _loadTrends() {
    const now = Date.now();
    const kept = this._ui.trends;
    const due = readingsOf(shownRoom(this._layout, this._ui)).filter((each) => now - (kept.get(trendKey(each))?.asked ?? 0) >= WATER_EVERY);
    if (!due.length) return;
    const note = (each, news) => kept.set(trendKey(each), { ...kept.get(trendKey(each)), ...news });
    for (const each of due) note(each, { asked: now });
    try {
      const rows = Object.assign({}, ...await Promise.all(trendRequests(due, now).map((request) => this._hass.callWS(request))));
      for (const each of due) note(each, { at: now, points: changes(rows[each[1]], each), failed: false });
    } catch {
      for (const each of due) note(each, { asked: now - WATER_EVERY + MINUTE, failed: true }); // Keep what there is, and ask again in a minute.
    }
    this._draw();
  }

  /** Touching a chart says what it was at that time, for a few seconds. */
  _point(event) {
    const area = event.target.closest?.("[data-trend]");
    if (!area) { if (this._ui.point) this._set({ point: null }); return; }
    const { left, width } = area.getBoundingClientRect();
    clearTimeout(this._pointTimer);
    this._pointTimer = setTimeout(() => this._set({ point: null }), 4000);
    this._set({ point: { key: area.dataset.trend, at: (event.clientX - left) / width } });
  }

  async _loadWater() {
    const id = this._layout.slots.water_meter;
    const zone = this._hass.config.time_zone;
    const start = startOfDay(Date.now(), zone, -6); // This calendar week is always inside these seven days.
    if (!id || this._waterBusy || (this._waterWeek === start && Date.now() - (this._waterAt ?? 0) < WATER_EVERY)) return;
    this._waterBusy = true;
    this._waterAt = Date.now();
    try {
      const rows = await this._hass.callWS({
        type: "history/history_during_period", start_time: new Date(start).toISOString(), entity_ids: [id],
        include_start_time_state: true, significant_changes_only: false, minimal_response: true, no_attributes: true,
      });
      if (this._layout?.slots.water_meter === id) { this._waterWeek = start; this._ui.water = historyPoints(rows?.[id]); }
    } catch {
      // Keep this week's figures if there are any. Last week's would be wrong.
      if (this._waterWeek !== start) this._ui.water = null;
      this._waterAt = Date.now() - WATER_EVERY + MINUTE;
    } finally {
      this._waterBusy = false;
      this._draw();
    }
  }

  /** The last two weeks, from the recorder's own totals. Past hours don't change, so they are asked for once an hour. */
  async _loadDays() {
    const now = Date.now();
    const zone = this._hass.config.time_zone;
    const ids = energyIds(this._layout);
    const start = startOfDay(now, zone);
    const key = JSON.stringify([start, this._layout.slots, this._layout.devices]);
    if (!ids.length || this._daysBusy || (this._daysKey === key && now - (this._daysAt ?? 0) < WATER_EVERY)) return;
    this._daysBusy = true;
    if (this._daysKey !== key) { this._past = null; this._ui.days = null; }
    Object.assign(this, { _daysKey: key, _daysAt: now });
    const ask = (period, from, to) => this._hass.callWS({
      type: "recorder/statistics_during_period", start_time: new Date(from).toISOString(), ...(to ? { end_time: new Date(to).toISOString() } : {}),
      statistic_ids: ids, period, units: UNITS, types: ["change", "mean"],
    });
    try {
      const old = this._past && now - this._past.at < HOUR ? this._past : null;
      const [past, today] = await Promise.all([old ? old.rows : ask("hour", startOfDay(now, zone, -BACK), start), ask("5minute", start)]);
      if (this._daysKey === key) {
        this._past = old ?? { at: now, rows: past };
        this._ui.days = energyDays({ past, today }, this._hass, this._layout, now, zone);
      }
    } catch {
      this._daysAt = now - WATER_EVERY + MINUTE; // Keep what there is, and ask again in a minute.
      this._ui.days ??= [];
    } finally {
      this._daysBusy = false;
      this._draw();
    }
  }

  /** One still picture a minute, and only while it can be seen. */
  _loadCamera() {
    const state = stateOf(this._hass, this._layout.slots.water_camera);
    const picture = safePicture(state?.attributes?.entity_picture, this._hass);
    if (!picture || this._cameraBusy || Date.now() - (this._cameraAt ?? 0) < MINUTE - 2000) return;
    this._cameraBusy = true;
    this._cameraAt = Date.now();
    const url = `${picture}${picture.includes("?") ? "&" : "?"}seen=${Date.now()}`;
    const image = new Image();
    const done = (camera) => { image.onload = image.onerror = null; clearTimeout(slow); this._cameraBusy = false; this._ui.camera = camera; this._draw(); };
    const slow = setTimeout(() => done({ failed: true }), 20_000);
    image.onload = () => done({ url });
    image.onerror = () => done({ failed: true });
    image.src = url;
  }

  /* ----- Drawing ----- */

  _set(changes) { Object.assign(this._ui, changes); this._draw(); }

  _draw() {
    if (this._frame || !this._body || !this.isConnected) return;
    this._frame = requestAnimationFrame(() => { this._frame = null; this._paint(); });
  }

  _context() {
    const hass = this._hass;
    return { hass, layout: this._layout, ui: this._ui, now: Date.now(), zone: hass?.config?.time_zone, admin: Boolean(hass?.user?.is_admin), guard: this._guard.view, server: this._guard.server, shape: this._shape, tab: this._ui.editor || this._ui.setup ? null : this._ui.tab };
  }

  /** The colour of "Using now". It waits a little, so look again when the wait is over. */
  _usage() {
    clearTimeout(this._usageTimer);
    if (!this._layout) return;
    const now = Date.now();
    const usage = steady(this._ui.usage, usageLevel(stateOf(this._hass, this._layout.slots.demand), this._layout.limits), now);
    this._ui.usage = usage;
    if (usage.since !== null) this._usageTimer = setTimeout(() => this._draw(), usage.since + USAGE_WAIT - now + 50);
  }

  _paint() {
    if (!this._body || !this._hass) return;
    this._ui.connected = this._hass.connected !== false;
    useHome(this._hass, this._layout); // The alarm screens need the clock setting too, even with no house pages.
    this._usage();
    this._ui.clock = this._layout?.household === "clock" ? familyClock(this._ui.clock, everyone({ hass: this._hass, layout: this._layout, now: Date.now() }), this._layout.places) : null;
    const context = this._context();
    const { ui, guard } = context;
    const editing = ui.editor && context.admin;
    const stage = guard.data ? alarmStage(guard.data, guard) : null;
    const camera = stage && stage !== "done" && alarmCamera(camerasOf(guard.data, this._hass), guard.data);
    const alarm = safely(() => alarmView(context, camera ? bigPicture(camera, context) : ""), `<div class="alarm break_in" role="dialog" tabindex="-1"><div class="told"><h1>${esc(guard.data?.headline)}</h1><p>This screen couldn’t be shown. Use Lookout on your phone.</p></div></div>`);
    const visitor = stage ? null : visiting(context);
    const over = visitor ? safely(() => visitorView(visitor, bigPicture({ id: visitor.camera, name: nameOf(this._hass, visitor.camera) }, context)), "") : alarm;
    const covered = stage ?? (visitor ? "visitor" : null);
    const page = () => {
      if (editing) return editView(context);
      if (ui.setup && context.admin) return setupView(context);
      if (ui.tab === "lookout") return lookoutPage(context);
      if (this._layout || !guard.data) return pageView(context);
      return `<div class="page">${top(context)}<main class="body"><div class="card fill" role="status"><p class="q">${esc(ui.waiting)}</p></div></main></div>`;
    };
    // An alarm covers the page, so there is no need to redraw what nobody can see.
    const html = stage && this._page ? this._page : safely(page, BROKEN);
    // At night a wall tablet stays dark, whatever the house pages use.
    const night = guard.data?.tablet && (guard.data.tablet_night ?? guard.data.mode === "night");
    const dark = night || (this._layout ? isDark(this._hass, editing && ui.editor.draft ? ui.editor.draft.theme : this._layout.theme) : Boolean(this._hass.themes?.darkMode));
    const look = `root ${this._shape ?? ""} ${dark ? "night" : ""}`.replace(/\s+/g, " ").trim();
    if (this._root.className !== look) this._root.className = look;
    this.style.background = dark ? "#0C1211" : "#EEF2F1";
    for (const [target, key, markup] of [[this._body, "_page", html], [this._alarm, "_alert", over], [this._notices, "_said", notices(context, stage && stage !== "done") + asideView(context)]]) {
      if (this[key] === markup) continue;
      this[key] = markup;
      const template = document.createElement("template");
      template.innerHTML = markup;
      morph(target, template.content);
    }
    const heard = announce(context);
    if (this._spoken.textContent !== heard) this._spoken.textContent = heard;
    if (covered !== this._stage) {
      if (covered && !this._stage) this._before = this.shadowRoot.activeElement;
      this._body.inert = Boolean(covered);
      if (!covered) this._before?.focus?.();
      else if (!this._alarm.contains(this.shadowRoot.activeElement)) this._alarm.firstElementChild?.focus();
      this._stage = covered;
    }
    this._dial();
    this._guard.painted(context, visitor ? "visitor" : Boolean(stage));
    if (this._focus) {
      const wanted = this._focus;
      this._focus = null;
      const target = this._root.querySelector(wanted);
      (target?.disabled ? target.parentElement.querySelector("button:not(:disabled)") : target)?.focus();
    }
  }

  /** The family clock is as big as its space allows. Only proportions are used: browsers don't agree on lengths inside a zoomed page. */
  _dial() {
    const room = this._body.querySelector(".dial-room")?.getBoundingClientRect();
    if (room?.width > 0) this._root.style.setProperty("--dial", `${(Math.min(1, room.height / room.width) * 100).toFixed(2)}%`);
  }

  _say(message) {
    clearTimeout(this._messageTimer);
    this._messageTimer = setTimeout(() => this._set({ message: null }), 8000);
    this._set({ message });
  }

  /* ----- Taps ----- */

  _click(event) {
    if (event.target.matches?.("[data-veil]")) { this._unpick(); return; }
    if (event.target.matches?.("[data-close-code]")) { this._guard.do_cancel_code(); return; }
    if (event.target.closest?.("[data-hold]")) { this._guard.askSiren(event); return; }
    const target = event.target.closest?.("[data-do]");
    if (!target || target.disabled) return;
    const { do: name } = target.dataset;
    if (name.startsWith("setup-")) setupActions[name]?.call(this, target.dataset, event);
    else if (this[`_do_${name}`]) this[`_do_${name}`](target.dataset);
    else this._guard[`do_${name}`]?.(target.dataset);
  }

  _key(event) {
    const picking = this._ui.editor?.picker ?? this._ui.setup?.picker;
    if (!picking) return;
    if (event.key === "Escape") { event.stopPropagation(); this._unpick(); }
    if (event.key !== "Tab") return;
    const stops = [...this._body.querySelectorAll(".picker :is(button,input)")];
    const at = stops.indexOf(this.shadowRoot.activeElement);
    const to = event.shiftKey ? (at <= 0 ? stops.length - 1 : -1) : at === stops.length - 1 ? 0 : -1;
    if (to >= 0) { event.preventDefault(); stops[to].focus(); }
  }

  _unpick() { if (this._ui.setup) setupActions["setup-unpick"].call(this, {}); else this._do_unpick(); }

  _do_setup({ step }) {
    this._closeMap();
    setupActions.open.call(this, { step });
    window.scrollTo?.(0, 0);
  }

  _do_sidebar() { this.dispatchEvent(new Event("hass-toggle-menu", { bubbles: true, composed: true })); }
  _do_dismiss() { this._set({ message: null }); }
  _do_room({ value }) { this._do_tab({ value: "rooms", room: value }); }

  /** Which day's costs to show: a number of days ago. */
  _do_back({ value }) { this._set({ back: Math.max(0, Math.min(BACK, Number(value) || 0)) }); this._guard.moved(); }

  /** Open the map where someone is. */
  _do_person({ value }) { this._do_tab({ value: "map", spot: value }); }

  _do_tab({ value, room, spot = null }) {
    if (this._ui.tab === "map" && (value !== "map" || spot !== this._ui.spot)) this._closeMap();
    const scroll = this._ui.tab !== value;
    this._set({ tab: value, back: 0, spot, point: null, ...(room ? { room } : {}) });
    if (value === "map" && !this._map && this._layout) this._openMap();
    this._guard.moved();
    if (scroll) { this._body.querySelector(".room")?.scrollTo(0, 0); window.scrollTo?.(0, 0); }
    this._fetch();
  }

  /* ----- Controls ----- */

  _find(key) {
    for (const room of this._layout?.rooms ?? []) {
      for (const control of room.controls) if (controlKey(room, control) === key) return controlView(this._hass, control, Date.now(), this._hass.config.time_zone);
    }
    return null;
  }

  _do_toggle({ value: key }) {
    const view = this._find(key);
    if (!view || view.offline || this._ui.pending[key]) return;
    this._send(key, view, !view.on, view.on ? "Turning off…" : "Turning on…");
  }

  /** A block in the status row that switches something. */
  _do_tap({ value: key }) {
    const item = statusItems(this._hass, this._layout.slots, [], Date.now()).find((each) => each.key === key);
    if (!item?.tap || this._ui.pending[`tap:${key}`]) return;
    const view = tapView(this._hass, item.tap, nameOf(this._hass, item.tap));
    if (!view) { this._say(`${nameOf(this._hass, item.tap)} isn’t available just now.`); return; }
    this._send(`tap:${key}`, view, !view.on, view.on ? "Turning off…" : "Turning on…");
  }

  /** Several quick taps make one change. */
  _do_step({ value: key, by }) {
    const view = this._find(key);
    const from = this._ui.pending[key]?.value ?? view?.value;
    if (!view || view.offline || from === null || from === undefined) return;
    const steps = Math.round((from - view.min) / view.step + Number(by));
    const value = Number(Math.min(view.max, Math.max(view.min, view.min + steps * view.step)).toFixed(4));
    this._later(key, value, `Setting to ${view.show(value)}`, 700);
  }

  /** Wait for the tapping or sliding to stop, then send the last value. */
  _later(key, value, say, wait) {
    this._settle(key);
    const pending = this._ui.pending[key] = { value, say };
    pending.timer = setTimeout(() => {
      const view = this._find(key);
      if (!view || view.offline) { this._settle(key); this._draw(); return; }
      this._send(key, view, value, say);
    }, wait);
    this._draw();
  }

  _settle(key) {
    const pending = this._ui.pending[key];
    if (!pending) return;
    clearTimeout(pending.timer);
    pending.stop?.();
    delete this._ui.pending[key];
  }

  async _send(key, view, want, say) {
    this._settle(key);
    const before = stateOf(this._hass, view.entity);
    const call = command(view, want, before);
    if (!call) { this._say(`${view.name} can’t be switched that way.`); return; }
    const pending = this._ui.pending[key] = { value: typeof want === "number" ? want : undefined, say };
    this._draw();
    const mine = () => this._ui.pending[key] === pending;
    try {
      await this._hass.callService(...call, undefined, false);
    } catch (error) {
      if (mine()) this._settle(key);
      this._say(this._why(error, view.name));
      return;
    }
    // Show what really happened: wait for the state to move, for a short time.
    if (!mine()) return;
    const started = Date.now();
    const look = () => {
      if (!mine()) return;
      if (stateOf(this._hass, view.entity) !== before) { this._settle(key); this._draw(); return; }
      if (Date.now() - started < ANSWER_TIME) { pending.timer = setTimeout(look, 200); return; }
      this._settle(key);
      this._draw();
      const same = typeof want === "number" ? [view.value, view.level].includes(want) : view.on === want;
      if (!same) this._say(`${view.name} hasn’t responded yet.`);
    };
    look();
  }

  _why(error, name) {
    if (this._hass.connected === false) return "Home Assistant can’t be reached. Try again in a moment.";
    if (error?.code === "unauthorized" || /unauthori[sz]ed/i.test(error?.message ?? "")) return `This account isn’t allowed to change ${name}.`;
    return `${name} couldn’t be changed. Try again.`;
  }

  async _do_lights_off() {
    const lights = lightsOn(this._hass, this._layout.rooms);
    if (!lights.length || this._ui.lightsBusy) return;
    this._set({ lightsBusy: true });
    const groups = Map.groupBy ? Map.groupBy(lights, domainOf) : lights.reduce((map, id) => map.set(domainOf(id), [...(map.get(domainOf(id)) ?? []), id]), new Map());
    const results = await Promise.allSettled([...groups].map(([domain, ids]) => this._hass.callService(domain, "turn_off", { entity_id: ids }, undefined, false)));
    this._set({ lightsBusy: false });
    const failed = results.find((result) => result.status === "rejected");
    if (failed) this._say(this._why(failed.reason, "Some of the lights"));
  }

  /* ----- Sliders, boxes and lists ----- */

  _input(event) {
    const { target } = event;
    if (this._ui.setup) { setupActions.input.call(this, target.dataset, event); return; }
    const { slide, text, search } = target.dataset;
    if (slide) {
      target.held = true; // New readings must not move a slider that is being dragged.
      const view = this._find(slide);
      if (!view) return;
      const value = snap(Number(target.value), view.step);
      this._settle(slide);
      this._ui.pending[slide] = { value, say: value ? `${value}%` : "Off", drag: true };
      this._draw();
    } else if (text) {
      const at = text.lastIndexOf("/");
      const owner = follow(this._ui.editor.draft, text.slice(0, at))?.item;
      if (!owner) return;
      const key = text.slice(at + 1);
      const optional = key === "name" && (text.startsWith("people/") || text.includes("/controls/"));
      owner[key] = target.value.trim() ? target.value : optional ? null : "";
      this._ui.editor.changed = true;
    } else if (search !== undefined) { this._ui.editor.picker.query = target.value; this._draw(); }
  }

  _change(event) {
    const { target } = event;
    if (this._ui.setup) { setupActions.change.call(this, target.dataset, event); return; }
    if (target.dataset.day !== undefined) { target.held = !this._guard.pickDay(target.value); return; }
    const { slide, select, area, tick, number } = target.dataset;
    if (slide) {
      target.held = false;
      const view = this._find(slide);
      if (!view || view.offline) { this._settle(slide); this._draw(); return; }
      const value = snap(Number(target.value), view.step);
      this._later(slide, value, value ? `Setting to ${value}%` : "Turning off…", 250);
      return;
    }
    const { editor } = this._ui;
    if (!editor?.draft) return;
    if (target.dataset.amount) {
      const value = amount(target.value, target.dataset.any !== undefined);
      if (value !== undefined) {
        const [key, part] = target.dataset.amount.split("/");
        if (part) editor.draft[key][part] = value; else editor.draft[key] = value;
      }
      this._touch();
      if (value === undefined) { editor.problem = "Type the price as a number, such as 3.85."; this._draw(); }
      return;
    }
    if (area) linkArea(editor.draft, area, target.value, editor.areas, editor.control_styles);
    else if (select || tick) {
      const path = select ?? tick;
      const at = path.lastIndexOf("/");
      const owner = at < 0 ? editor.draft : follow(editor.draft, path.slice(0, at)).item;
      owner[path.slice(at + 1)] = tick ? target.checked : number !== undefined ? Number(target.value) : target.value;
    } else { this._draw(); return; }
    this._touch();
  }

  /** A drag that ends without a change event must not leave the slider stuck. */
  _release({ target }) {
    const key = target.dataset?.slide;
    if (!key) return;
    setTimeout(() => {
      target.held = false;
      if (this._ui.pending[key]?.drag) { this._settle(key); this._draw(); }
    }, 300);
  }

  /* ----- Map ----- */

  _located() {
    const has = (id) => Number.isFinite(stateOf(this._hass, id)?.attributes?.latitude);
    return everyone(this._context()).map((person) => ({ id: person.id, entity: [person.entity, person.tracker].find(has), name: person.name })).filter((each) => each.entity);
  }

  async _openMap() {
    const people = this._located();
    if (!people.length) { this._set({ map: "empty" }); return; }
    const attempt = this._mapTry = {};
    this._mapPeople = JSON.stringify(people);
    this._set({ map: "loading" });
    const { spot } = this._ui;
    const found = people.some(({ id }) => id === spot);
    if (spot && !found) this._say(`${everyone(this._context()).find(({ id }) => id === spot)?.name ?? "This person"} isn’t sharing a location, so the map shows everyone else.`);
    // Everyone is on the map, but it only keeps the chosen person in view.
    const entities = people.map(({ id, entity, name }) => ({ entity, name, ...(found && id !== spot ? { focus: false } : {}) }));
    try {
      const helpers = await within(cardHelpers(), 15_000);
      if (this._mapTry !== attempt) return;
      const card = helpers.createCardElement({ type: "map", entities, auto_fit: true, ...(found ? { default_zoom: 16 } : {}), theme_mode: this._root.classList.contains("night") ? "dark" : "light" });
      card.hass = this._hass;
      card.layout = "grid"; // Fill the space instead of keeping a shape.
      this._paint();
      const host = this._body.querySelector('[data-keep="map"]');
      if (!host) return;
      host.replaceChildren(card);
      this._map = card;
      await within(customElements.whenDefined("ha-map"), 15_000);
      await within(this._mapDrawn(card), 10_000);
      if (this._mapTry === attempt) this._set({ map: "ready" });
    } catch {
      if (this._mapTry !== attempt) return;
      this._closeMap();
      this._set({ map: "failed" });
    }
  }

  async _mapDrawn(card) {
    while (this._map === card) {
      await card.updateComplete;
      const map = card.shadowRoot?.querySelector("ha-map");
      if (map?.offsetHeight > 0 && map.shadowRoot?.childElementCount) return;
      await new Promise((next) => setTimeout(next, 100));
    }
  }

  _closeMap() {
    this._mapTry = null;
    this._map?.remove();
    this._map = null;
    this._ui.map = "loading";
  }

  _do_map_again() { this._openMap(); }

  /* ----- Edit ----- */

  async _do_edit() {
    this._closeMap();
    this._set({ editor: { section: "rooms", room: null, control: null, picker: null } });
    const { editor } = this._ui;
    try {
      const { layout, ...rest } = await this._hass.callWS({ type: `${DOMAIN}/edit` });
      Object.assign(editor, rest, { draft: copy(layout), problem: null, conflict: false, changed: false });
    } catch (error) {
      editor.problem = error?.code === "unauthorized" ? "Only an administrator can change the house pages." : "The editor couldn’t be opened. Try again.";
    }
    this._draw();
  }

  _touch() {
    this._ui.editor.changed = true;
    this._ui.editor.problem = null;
    this._draw();
  }

  _close() {
    this._ui.editor = null;
    this._set({ tab: "home" });
    window.scrollTo?.(0, 0);
    this._fetch();
  }

  _do_cancel() { if (this._ui.editor.changed) { this._ui.editor.leaving = true; this._draw(); } else this._close(); }
  _do_stay() { this._ui.editor.leaving = false; this._draw(); }
  _do_leave() { const to = this._ui.editor.leaving; if (typeof to === "string") this._settings(to); else this._close(); }
  /** From one part of Settings to another. Unsaved changes are asked about first. */
  _do_settings({ value: to }) {
    const { editor, setup } = this._ui;
    if (setup) { toSettings(this, to); return; }
    if (!editor || to === "house") return;
    if (editor.changed) { editor.leaving = to; this._draw(); } else this._settings(to);
  }
  _settings(to) { this._ui.editor = null; this._do_setup({ step: to }); }
  _do_reload() { this._do_edit(); }

  async _do_save() {
    const { editor } = this._ui;
    if (editor.saving) return;
    editor.problem = unnamed(editor.draft);
    if (editor.problem) { this._draw(); return; }
    editor.saving = true;
    this._draw();
    try {
      await this._hass.callWS({ type: `${DOMAIN}/save`, revision: editor.revision, layout: editor.draft });
      if (this._ui.editor === editor) this._close();
      this._say("Saved.");
    } catch (error) {
      if (error?.code === "conflict") editor.conflict = true;
      else editor.problem = error?.code === "invalid" ? error.message : error?.code === "unauthorized" ? "Only an administrator can change the house pages." : "That couldn’t be saved. Try again.";
    }
    editor.saving = false;
    this._draw();
  }

  _do_section({ value }) { Object.assign(this._ui.editor, { section: value, room: null, control: null }); this._draw(); }
  _do_show({ path }) { const { item } = follow(this._ui.editor.draft, path); item.visible = !item.visible; this._touch(); }
  _do_open_room({ value }) { Object.assign(this._ui.editor, { room: value || null, control: null }); this._draw(); }
  _do_open_control({ value }) { const { editor } = this._ui; editor.control = editor.control === value ? null : value; this._draw(); }

  _do_move({ path, by }) {
    if (!move(this._ui.editor.draft, path, Number(by))) return;
    this._focus = `[data-key="${CSS.escape(`${path}:${by}`)}"]`;
    this._touch();
  }

  _do_remove({ path }) { remove(this._ui.editor.draft, path); this._touch(); }
  _do_remove_room({ path }) { remove(this._ui.editor.draft, path); this._ui.editor.room = null; this._touch(); }

  _do_clear({ path }) {
    const at = path.lastIndexOf("/");
    follow(this._ui.editor.draft, path.slice(0, at)).item[path.slice(at + 1)] = null;
    this._touch();
  }

  _do_add_room() {
    const id = newId();
    this._ui.editor.draft.rooms.push({ id, name: "New room", area_id: null, temperature: null, humidity: null, light_level: null, controls: [], known: [] });
    Object.assign(this._ui.editor, { room: id, control: null });
    this._touch();
  }

  _do_offer({ path, value, entry }) {
    const { draft, control_styles: styles } = this._ui.editor;
    follow(draft, path).item.controls.push(newControl(value, entry, styles));
    this._touch();
  }

  _do_pick({ path }) { this._ui.editor.picker = { path, query: "" }; this._focus = "[data-search]"; this._draw(); }

  _do_fix({ value }) {
    const found = problemPath(this._ui.editor.draft, this._ui.editor.problems[value]);
    if (found) this._do_pick({ path: found.path });
  }

  _do_drop({ value }) { dropProblem(this._ui.editor.draft, this._ui.editor.problems[value]); this._touch(); }

  _do_unpick() {
    const { picker } = this._ui.editor;
    if (!picker) return;
    this._ui.editor.picker = null;
    this._focus = `[data-do="pick"][data-path="${CSS.escape(picker.path)}"]`;
    this._draw();
  }

  _do_picked({ value }) {
    const { draft, picker, control_styles: styles } = this._ui.editor;
    choose(draft, picker.path, value, styles);
    this._do_unpick();
    this._touch();
  }
}

if (typeof customElements !== "undefined" && !customElements.get(ELEMENT)) customElements.define(ELEMENT, HouseLookoutPage);
