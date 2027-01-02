// House Lookout: the working side of the Lookout page and alarm screens. Listens, sends, times and tidies up. The markup is in lookout.js and alarm.js.
import { MINUTE, safePicture, stateOf } from "./logic.js";
import { CODE_IDLE, HOLD_TIME, LEAST, MOST, alarmKey, alarmStage, alarming, boxed, canPutAside, doneOver, needsCode, purpose, tabletMove } from "./alarm.js";
import { dayStart, range, wantedCameras } from "./lookout.js";
import { shownTabs } from "./views.js";

const SECURITY = "house_lookout/security";
const STILLS_EVERY = 10_000;
const STILL_OLD = 35_000;
const LIVE_RETRY = 5 * MINUTE;
const PICTURES_RENEW = 45 * 60_000;
const LIVE_RENEW = 30 * MINUTE; // A stream left open all night slowly fills an old tablet's memory.
const LEFT_ALONE = 2 * MINUTE;
const NO_ANSWER = "No answer from Home Assistant. Check whether it worked, then try again.";

/** Keep one subscription going: try again after a failure, and start afresh when Home Assistant comes back. */
export class Link {
  constructor(type, { receive, lost = () => {}, back = () => {} }) { Object.assign(this, { type, receive, lost, back }); }

  close() {
    this._now = null;
    clearTimeout(this._retry);
    this._off?.();
    this._stop?.();
    this._off = this._stop = null;
  }

  async open(connection) {
    this.close();
    if (!connection) return;
    const now = this._now = {};
    const again = () => { this.lost(); this.open(connection); this.back(); };
    connection.addEventListener("ready", again);
    this._off = () => connection.removeEventListener("ready", again);
    const retry = () => {
      if (this._now !== now) return;
      this.lost();
      this._tries = Math.min(5, (this._tries ?? 0) + 1);
      clearTimeout(this._retry);
      this._retry = setTimeout(() => this.open(connection), 2000 * this._tries);
    };
    try {
      const unsubscribe = await connection.subscribeMessage((data) => {
        if (this._now !== now) return;
        if (data) { this._tries = 0; this.receive(data); } else retry();
      }, { type: this.type }, { resubscribe: false });
      const stop = () => { try { Promise.resolve(unsubscribe()).catch(() => {}); } catch { /* It has already gone. */ } };
      if (this._now === now) this._stop = stop;
      else stop();
    } catch {
      retry();
    }
  }
}

/** The video or moving picture inside a Home Assistant card, however deep it is. */
function moving(node, depth = 0) {
  if (!node || depth > 8) return null;
  for (const each of node.querySelectorAll?.("*") ?? []) {
    if (each.nodeName === "VIDEO" || (each.nodeName === "IMG" && each.src.includes("camera_proxy_stream"))) return each;
    const found = each.shadowRoot && moving(each.shadowRoot, depth + 1);
    if (found) return found;
  }
  return node.shadowRoot ? moving(node.shadowRoot, depth + 1) : null;
}

export class Guard {
  constructor(page, { cards, within }) {
    Object.assign(this, { page, cards, within });
    this.view = {
      data: null, live: false, why: "loading", heard: null, aside: null, code: null, sure: null, holding: null, busy: null, done: null,
      camera: null, stills: new Map(), playing: null, picked: null, filter: "all", all: false, day: null, choosing: false,
      history: { events: [], at: 0, failed: false }, pictures: new Map(), test: null,
    };
    this.link = new Link(`${SECURITY}/subscribe`, { receive: (data) => this._receive(data), lost: () => this._lost() });
    this._loading = new Set();
    this._failed = new Map();
    this._touched = performance.now();
  }

  /** The server's time in seconds, carried on by a clock that nobody can change. */
  get server() { return this.view.data ? this.view.data.now + (performance.now() - this._at) / 1000 : Date.now() / 1000; }

  open() {
    this._listening?.abort();
    clearTimeout(this._slow);
    this._slow = setTimeout(() => { if (this.view.why === "loading" && !this.view.live) { this.view.why = "gone"; this.page._draw(); } }, 8000);
    this.link.open(this.page._hass?.connection);
    const signal = (this._listening = new AbortController()).signal;
    const touch = (event) => {
      this._touched = performance.now();
      if (event.type === "pointerdown") this._down = true;
      if (event.type === "pointerup" || event.type === "pointercancel") this._down = false;
      this._arrange();
      this._using();
    };
    for (const name of ["pointerdown", "pointerup", "pointercancel", "keydown", "wheel", "input"]) window.addEventListener(name, touch, { signal, capture: true, passive: true });
    window.addEventListener("keydown", (event) => this._key(event), { signal });
  }

  close() {
    this.link.close();
    this._listening?.abort();
    this._letGo();
    this._clearCode();
    this._closeLive();
    for (const timer of [this._slow, this._second, this._stillTimer, this._historyTimer, this._moveTimer, this._codeTimer, this._doneTimer]) clearTimeout(timer);
    this._stillTimer = null;
    this._loading.clear();
    Object.assign(this.view, { live: false, why: "loading", done: null, sure: null });
  }

  /* ----- What House Lookout says ----- */

  _lost() {
    this.view.live = false;
    this._letGo();
    if (this.view.why !== "loading") this.view.why = "gone";
    this.page._draw();
  }

  /** Home Assistant itself being away counts as lost, whatever the last message said. */
  connected(yes) {
    if (yes && this.view.why === "lost") this.view.why = "gone";
    if (!yes) { this.view.live = false; this.view.why = "lost"; this._letGo(); }
  }

  _receive(data) {
    const { view } = this;
    const old = view.data;
    view.data = data;
    this.page._aside?.();
    this._at = performance.now();
    if (!Number.isFinite(data.now)) data.now = Date.now() / 1000;
    view.live = data.ready !== false;
    view.why = "gone";
    view.heard = data.now * 1000;
    if (data.incident?.id !== old?.incident?.id) {
      view.sure = null;
      if (view.code?.press) this._clearCode();
      if (data.incident) Object.assign(view, { camera: null, picked: null });
    }
    const key = alarmKey(data);
    if (key !== view.aside) view.aside = null;
    if (key !== alarmKey(old)) {
      this._stage = performance.now();
      view.sure = null;
      // What someone was about to do gives way to the alarm. The numbers typed so far still count.
      if (key && boxed(view.code)) { const { mode, press, ...rest } = view.code; view.code = rest; }
      if (!key && !boxed(view.code)) this._clearCode();
      if (key && alarmStage(data, view) !== "done") view.done = null;
    }
    if (view.code?.mode === data.mode) this._clearCode();
    if (data.tablet) {
      const night = this._isNight();
      if (night !== (this._night ?? false)) this._go = night ? "lookout" : data.mode === "off" ? this._first() : null;
      this._night = night;
      this._arrange();
    }
    this.page._draw();
  }

  /* ----- After every drawing ----- */

  painted(context, alarm) {
    const { view } = this;
    const lookout = context.tab === "lookout" && !alarm;
    const showing = !document.hidden && this.page.isConnected;
    clearTimeout(this._second);
    const counting = view.live && (view.data?.countdown || view.data?.sirens || view.data?.incident);
    if (showing && counting && (alarm || lookout)) this._second = setTimeout(() => this.page._draw(), 1010 - ((this.server * 1000) % 1000));
    if (view.holding && !this.page.shadowRoot.querySelector(`[data-hold="${CSS.escape(view.holding)}"]`)) this._letGo();
    this._context = context;
    const wanted = showing ? wantedCameras(context, alarm) : { stills: [], live: null };
    this._stills(wanted.stills, wanted.live ?? wanted.stills[0]);
    this._live(wanted.live, this.page.shadowRoot.querySelector(alarm ? ':is(.alarm,.visitor) [data-keep="live"]' : '.page [data-keep="live"]'));
    if (showing && lookout && view.live && view.data.finished) this._history();
  }

  /** The screen is off or another tab is in front. */
  sleep() {
    clearTimeout(this._second);
    this._stills([]);
    this._live(null);
    this._letGo();
  }

  /** Once a minute. A tablet left alone goes back to how it starts. */
  tick() {
    this._arrange();
    if (this.view.data?.tablet && performance.now() - this._touched > LEFT_ALONE) {
      Object.assign(this.view, { camera: null, picked: null, filter: "all", all: false, day: null, choosing: false, sure: null, test: null });
    }
  }

  /* ----- Cameras ----- */

  _stills(ids, large) {
    const { stills, playing } = this.view;
    for (const id of stills.keys()) if (ids.length && !ids.includes(id)) stills.delete(id);
    clearTimeout(this._stillTimer);
    if (!ids.length) return;
    const waits = ids.map((id) => {
      const still = stills.get(id) ?? {};
      stills.set(id, still);
      if (id === playing) return STILLS_EVERY;
      if (still.url && this.server * 1000 - still.at > STILL_OLD) still.url = null; // Too old to stand for now.
      const wait = id === large && !still.large ? 0 : STILLS_EVERY - (performance.now() - (still.tried ?? -Infinity));
      if (wait <= 0 && !this._loading.has(id)) this._loadStill(id, still, id === large);
      return wait <= 0 ? STILLS_EVERY : wait;
    });
    this._stillTimer = setTimeout(() => { this._checkLive(); this.page._draw(); }, Math.max(500, Math.min(...waits)));
  }

  _loadStill(id, still, large) {
    Object.assign(still, { tried: performance.now(), large });
    const picture = safePicture(stateOf(this.page._hass, id)?.attributes?.entity_picture, this.page._hass);
    if (!picture) { still.gone = true; return; }
    this._loading.add(id);
    const url = `${picture}${picture.includes("?") ? "&" : "?"}${large ? "width=960&height=540" : "width=416&height=234"}&seen=${Date.now()}`;
    const image = new Image();
    const done = (good) => {
      image.onload = image.onerror = null;
      clearTimeout(slow);
      this._loading.delete(id);
      if (good) Object.assign(still, { url, at: this.server * 1000, gone: false });
      else { image.src = ""; still.gone = !still.url; }
      this.page._draw();
    };
    const slow = setTimeout(() => done(false), 20_000);
    image.onload = () => done(true);
    image.onerror = () => done(false);
    image.src = url;
  }

  /** One live camera at a time, only while it can be seen. */
  _live(id, host) {
    const now = this._stream;
    if (now && (now.id !== id || now.host !== host || (now.card && !host.contains(now.card)))) this._closeLive();
    if (!id || !host || this._stream || performance.now() - (this._failed.get(id) ?? -Infinity) < LIVE_RETRY) return;
    this._openLive(id, host);
  }

  async _openLive(id, host) {
    const stream = this._stream = { id, host, at: performance.now() };
    const mine = () => this._stream === stream;
    try {
      const helpers = await this.within(this.cards(), 15_000);
      if (!mine()) return;
      const nothing = { action: "none" };
      const card = helpers.createCardElement({ type: "picture-entity", entity: id, camera_view: "live", fit_mode: "cover", show_name: false, show_state: false, tap_action: nothing, hold_action: nothing, double_tap_action: nothing });
      card.hass = this.page._hass;
      card.layout = "grid"; // Fill the space instead of keeping a shape.
      stream.card = card;
      host.replaceChildren(card);
      await this.within((async () => {
        while (mine() && !this._plays(stream)) await new Promise((next) => setTimeout(next, 250));
      })(), 20_000);
      if (!mine()) return;
      this._shape(stream);
      this.view.playing = id;
    } catch {
      if (!mine()) return;
      this._closeLive();
      this._failed.set(id, performance.now());
    }
    this.page._draw();
  }

  /** Home Assistant's player keeps the camera's shape, so make the space for it that shape too. */
  _shape({ card, host }) {
    const media = moving(card);
    const [width, height] = [media?.videoWidth || media?.naturalWidth, media?.videoHeight || media?.naturalHeight];
    if (width > 0 && height > 0) host.style?.setProperty("--shape", String(width / height));
  }

  /** Whether the picture has really moved on since the last look. A frozen one must never pass for live. */
  _plays(stream) {
    const media = moving(stream.card);
    if (!media) return false;
    if (media.nodeName === "IMG") return media.naturalWidth > 0;
    const moved = media.currentTime > 0 && media.currentTime !== stream.time;
    stream.time = media.currentTime;
    return moved && media.readyState >= 2;
  }

  _checkLive() {
    const stream = this._stream;
    if (!stream || this.view.playing !== stream.id) return;
    const stuck = !this._plays(stream);
    if (!stuck && performance.now() - stream.at < LIVE_RENEW) return;
    this._closeLive();
    if (stuck) this._failed.set(stream.id, performance.now());
  }

  _closeLive() {
    this._stream?.card?.remove();
    this._stream = null;
    this.view.playing = null;
  }

  set hass(hass) { if (this._stream?.card) this._stream.card.hass = hass; }

  /* ----- History ----- */

  _history() {
    const { view } = this;
    const { data } = view;
    const { from, to } = range(view.day, this.server * 1000, this.page._hass.config.time_zone);
    const about = JSON.stringify([from, data.level, data.mode, data.incident?.id, data.incident?.times?.length, data.areas.map((area) => area.at)]);
    const since = performance.now() - (this._historyAt ?? -Infinity);
    if (this._historyBusy || (this._historyAbout === about && since < MINUTE)) return;
    // Many things can change at once, so ask again only every few seconds. A new day is worth asking for now.
    if (since < 3000 && this._historyFrom === from) {
      clearTimeout(this._historyTimer);
      this._historyTimer = setTimeout(() => this.page._draw(), 3100 - since);
      return;
    }
    Object.assign(this, { _historyAbout: about, _historyFrom: from, _historyAt: performance.now(), _historyBusy: true });
    this._ask({ type: `${SECURITY}/history`, from: Math.floor(from / 1000), to: Math.ceil(to / 1000) }).then(({ events }) => {
      if (this._historyFrom === from) this._events(events ?? []);
    }, () => { if (this._historyFrom === from) view.history = { ...view.history, failed: true }; }).finally(() => { this._historyBusy = false; this.page._draw(); });
  }

  /**
   * Every answer signs the pictures afresh, for an hour. Keep the addresses that already loaded,
   * so nothing flickers or loads twice, but never until they run out.
   */
  _events(events) {
    const { view } = this;
    const old = view.pictures;
    const now = performance.now();
    const renew = now - (this._signed ?? now) > PICTURES_RENEW;
    if (renew || this._signed === undefined) this._signed = now;
    this._fresh = new Map();
    view.pictures = new Map();
    for (const event of events) {
      const url = safePicture(event.picture, this.page._hass);
      if (!url) continue;
      this._fresh.set(event.id, url);
      const kept = renew ? null : old.get(event.id);
      view.pictures.set(event.id, kept && kept.split("?")[0] === url.split("?")[0] ? kept : url);
    }
    view.history = { events: [...events].sort((a, b) => a.at - b.at), at: Date.now(), failed: false };
  }

  /** A saved picture wouldn't load: try its newest address once, then do without it. */
  badPicture(id) {
    const { pictures } = this.view;
    const fresh = this._fresh?.get(id);
    if (fresh && pictures.get(id) !== fresh) pictures.set(id, fresh);
    else pictures.delete(id);
    this.page._draw();
  }

  /* ----- Sending ----- */

  _ask(message) { return this.within(this.page._hass.callWS(message), 10_000); }

  async _send(name, message) {
    const { view } = this;
    if (view.busy) return false;
    view.busy = name;
    this.page._draw();
    try {
      await this._ask(message);
      return true;
    } catch (error) {
      this.page._say(error?.code ? error.message : NO_ANSWER);
      return false;
    } finally {
      view.busy = null;
      view.sure = null;
      this.page._draw();
    }
  }

  /** Whether a tap came too soon after the screen changed under someone's finger. */
  get _early() { return performance.now() - (this._stage ?? -Infinity) < 800; }

  async do_press({ value }) {
    if (this._early) return;
    const { data } = this.view;
    const before = { key: alarmKey(data), mode: data.mode, home: data.level === "entry" };
    if (await this._send(value, { type: `${SECURITY}/press`, press: value }) && ["its_me", "all_ok"].includes(value)) this._over(before, false);
  }

  do_siren({ value }) { this._siren(value); }
  _siren(area) { this._send("hand_siren", { type: `${SECURITY}/press`, press: "hand_siren", area }); }

  do_sure({ value }) { if (!this._early) { this.view.sure = value; this.page._focus = ".alarm .yes, .ask-siren .btn"; this.page._draw(); } }
  do_unsure() { this.view.sure = null; this.page._draw(); }

  do_mode({ value }) {
    const { data } = this.view;
    if (data.mode === value) return;
    if (needsCode(data) && (value === "off" || (data.mode === "away" && value === "night"))) {
      this._askCode({ mode: value });
    } else this._send("mode", { type: `${SECURITY}/mode`, mode: value });
  }

  do_back_on({ value }) { this._finish(); this._send("mode", { type: `${SECURITY}/mode`, mode: value }); }
  do_finish() { this._finish(); }

  /** Someone says an alert inside was them. */
  do_was_me() {
    if (needsCode(this.view.data)) this._askCode({ press: "its_me" });
    else this.do_sure({ value: "its_me" });
  }

  /** Lookout is off, or let someone off. Say which, then go back to the house pages. */
  _over({ key, mode, home }, code) {
    const { view } = this;
    if (!key) { this.page._say("Thanks. That alert is over."); return; }
    if (mode === "night" && key.startsWith("warning")) { this.page._say("OK. Movement inside won’t alert you until it has been still for a while."); return; }
    view.done = { at: Date.now(), key, mode, home, code };
    clearTimeout(this._doneTimer);
    this._doneTimer = setTimeout(() => { if (doneOver(view.done, Date.now())) this._finish(); }, 6050);
    this.page._draw();
  }

  _finish() {
    this.view.done = null;
    if (this.view.data?.tablet) { this._go = null; this.page._do_tab({ value: this._first() }); }
    this.page._draw();
  }

  /* ----- The code. It is kept here, never in the page's markup ----- */

  _askCode(what) {
    this.view.code = { ...what, count: 0, error: null, busy: false };
    this._typed = "";
    this.page._focus = ".pad .key";
    this._codeWaits();
    this.page._draw();
  }

  _codeWaits() {
    clearTimeout(this._codeTimer);
    this._codeTimer = setTimeout(() => { this._clearCode(); this.page._draw(); }, CODE_IDLE);
  }

  _clearCode() { clearTimeout(this._codeTimer); this._typed = ""; this.view.code = null; }

  do_digit({ value }) { this._type(value); }

  _type(value) {
    if (this._early || this.view.code?.busy) return;
    const typed = this._typed ?? "";
    this._typed = value === "clear" ? "" : value === "delete" ? typed.slice(0, -1) : (typed + value).slice(0, MOST);
    this._byKeyboard = false;
    this.view.code = { ...this.view.code, count: this._typed.length, error: null, busy: false };
    this._codeWaits();
    this.page._draw();
  }

  do_cancel_code() { this._clearCode(); this.page._draw(); }

  do_all_ok() {
    if (this._early) return;
    if (!needsCode(this.view.data)) { this.do_press({ value: "all_ok" }); return; }
    this.view.code = { count: 0, error: null, busy: false };
    this.page._draw();
  }

  async do_send_code() {
    const { view } = this;
    const { data } = view;
    const code = this._typed ?? "";
    if (code.length < LEAST || view.code?.busy) return;
    const { press, mode } = purpose(data, view.code);
    if (!press && !mode) return;
    clearTimeout(this._codeTimer);
    this._typed = ""; // Gone from here as soon as it is sent.
    const asked = view.code = { ...view.code, count: code.length, error: null, busy: true };
    this.page._draw();
    const before = { key: alarmKey(data), mode: data.mode, home: data.level === "entry" };
    try {
      await this._ask(mode ? { type: `${SECURITY}/mode`, mode, code } : { type: `${SECURITY}/press`, press, code });
      this._clearCode();
      if (press === "its_me" || press === "all_ok") this._over(before, true);
    } catch (error) {
      if (view.code && (view.code === asked || view.code.busy)) view.code = { ...view.code, count: 0, busy: false, error: error?.code === "wrong_code" ? "Wrong code. Try again" : error?.code ? error.message : NO_ANSWER };
      this._codeWaits();
    }
    this.page._draw();
  }

  /** Real keys work anywhere on the screen while a code is wanted. */
  _key(event) {
    const { view, page } = this;
    const stage = view.data && alarmStage(view.data, view);
    const typing = boxed(view.code) || (stage && stage !== "done" && needsCode(view.data) && (stage !== "checking" || view.code));
    if (event.ctrlKey || event.metaKey || event.altKey || event.defaultPrevented) return;
    if (event.key === "Escape" && view.code) { this.do_cancel_code(); return; }
    if (event.key === "Escape" && stage && stage !== "done" && canPutAside(view.data, view)) { this.do_aside(); return; }
    if (event.key === "Tab" && boxed(view.code) && !stage) { this._trap(event); return; }
    if (!typing || (!stage && page.shadowRoot.activeElement?.nodeName === "INPUT")) return;
    if (/^\d$/.test(event.key)) { event.preventDefault(); this._type(event.key); this._byKeyboard = true; }
    else if (event.key === "Backspace" || event.key === "Delete") { event.preventDefault(); this._type("delete"); this._byKeyboard = true; }
    else if (event.key === "Enter" && this._byKeyboard && (this._typed ?? "").length >= LEAST) { event.preventDefault(); this.do_send_code(); }
  }

  _trap(event) {
    const root = this.page.shadowRoot;
    const stops = [...root.querySelectorAll(".codebox button:not(:disabled)")];
    const at = stops.indexOf(root.activeElement);
    if (!stops.length || (at > (event.shiftKey ? 0 : -1) && at < stops.length - (event.shiftKey ? 0 : 1))) return;
    event.preventDefault();
    stops.at(event.shiftKey ? -1 : 0).focus();
  }

  /* ----- Press and hold ----- */

  /** Starts the 1.5 seconds. Sliding off, lifting or losing touch stops it. */
  hold(event) {
    const button = event.target.closest?.("[data-hold]");
    if (!button || !this.view.live || this.view.busy || event.button > 0) return;
    this._letGo();
    this.view.holding = button.dataset.hold;
    const signal = (this._held = new AbortController()).signal;
    const drop = () => this._letGo();
    window.addEventListener("pointermove", ({ pointerId, clientX, clientY }) => {
      const box = button.getBoundingClientRect();
      if (pointerId === event.pointerId && (clientX < box.left || clientX > box.right || clientY < box.top || clientY > box.bottom)) drop();
    }, { signal });
    for (const name of ["pointerup", "pointercancel", "blur", "scroll"]) window.addEventListener(name, drop, { signal, capture: true });
    this._holdTimer = setTimeout(() => {
      const area = this.view.holding;
      this._letGo();
      this._siren(area);
    }, HOLD_TIME);
    this.page._draw();
  }

  _letGo() {
    clearTimeout(this._holdTimer);
    this._held?.abort();
    this._held = null;
    if (this.view.holding) { this.view.holding = null; this.page._draw(); }
  }

  /** A keyboard or a screen reader can't hold a button, so it asks instead. */
  askSiren(event) {
    if (event.detail) return;
    this.view.sure = "siren";
    this.page._focus = ".ask-siren .btn";
    this.page._draw();
  }

  /* ----- Small choices on the page ----- */

  do_aside() {
    if (!canPutAside(this.view.data, this.view)) return;
    this.view.aside = alarmKey(this.view.data);
    this.page._focus = ".recall";
    this.page._draw();
  }

  do_recall() { this.view.aside = null; this.page._draw(); }
  do_camera({ value }) { Object.assign(this.view, { camera: value, picked: this.view.data.tablet ? null : this.view.picked }); this.page._draw(); }
  do_saved({ value }) { this.view.picked = this.view.picked === value ? null : value; this.page._draw(); }
  do_back_live() { this.view.picked = null; this.page._draw(); }
  do_filter({ value }) { this.view.filter = value; this.page._draw(); }
  do_show_all() { this.view.all = !this.view.all; this.page._draw(); }

  do_event({ value, show }) {
    this.view.picked = value;
    this.page._draw();
    if (show) this.page.shadowRoot.querySelector(".past .view")?.scrollIntoView({ block: "nearest" });
  }

  do_another_day() { this.view.choosing = true; this.page._focus = "[data-day]"; this.page._draw(); }
  do_today() { this._day(null); this.view.choosing = false; }
  /** Whether it was a day that can be shown. Half-typed dates aren't. */
  pickDay(value) {
    const day = dayStart(value, this.server * 1000, this.page._hass.config.time_zone);
    if (day) this._day(day);
    return Boolean(day);
  }

  _day(day) {
    Object.assign(this.view, { day, picked: null, all: false, history: { events: [], at: 0, failed: false } });
    this._historyBusy = false;
    this.page._draw();
  }

  do_ask_test() { this.view.test = { stage: "ask" }; this.page._draw(); }
  do_end_test() { this.view.test = null; this.page._draw(); }
  async do_run_test() {
    this.view.test = { stage: "busy" };
    this.page._draw();
    try {
      const { results } = await this.within(this.page._hass.callWS({ type: "house_lookout/setup/test", what: "all" }), MINUTE);
      this.view.test = { stage: "done", results };
    } catch (error) {
      this.view.test = { stage: "done", error: error?.code ? error.message : NO_ANSWER };
    }
    this.page._draw();
  }

  /* ----- Wall tablets ----- */

  /** Night on a tablet is when Lookout is its main page: while Night is on, or between the times chosen for it. */
  _isNight() { return this.view.data.tablet_night ?? this.view.data.mode === "night"; }

  /** Tell Lookout someone is using this tablet, so it leaves the screen on. */
  _using() {
    if (!this.view.data?.tablet_touches || !this.view.live || performance.now() - (this._told ?? -Infinity) < 20_000) return;
    this._told = performance.now();
    this.page._hass.callWS({ type: `${SECURITY}/touched` }).catch(() => {});
  }

  do_shut({ value }) { this.view.shut = value; this.page._draw(); }

  /** The page a tablet starts on: the first one with anything on it. */
  _first() { return shownTabs({ layout: this.page._layout })[0][0]; }

  _arrange() {
    clearTimeout(this._moveTimer);
    const { view, page } = this;
    if (!view.data?.tablet || !view.live) return;
    const { tab, wait } = tabletMove({
      tablet: true, night: this._isNight(), go: this._go ?? null, home: this._first(), back: (view.data.tablet_return ?? 120) * 1000, tab: page._ui.back ? "an earlier day" : page._ui.tab, down: Boolean(this._down) && performance.now() - this._touched < MINUTE, idle: performance.now() - this._touched,
      busy: Boolean(page._ui.editor || page._ui.setup || view.done || view.code || alarming(view.data)),
    });
    if (tab) { this._go = null; if (page._ui.tab !== tab || page._ui.back) page._do_tab({ value: tab }); }
    else if (wait) this._moveTimer = setTimeout(() => this._arrange(), wait + 20);
  }

  /** The page changed tab, by a tap or by itself. */
  moved() { this._arrange(); }
}
