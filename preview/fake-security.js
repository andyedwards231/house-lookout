// A pretend Home Assistant for looking at the Lookout page. Nothing here talks to a real one, and the home is invented.
const HOUR = 3600;
const iso = (seconds) => new Date(seconds * 1000).toISOString();
const failure = (code, message) => Object.assign(new Error(message), { code, message });
export const CODE = "2468";

const picture = (name) => `/preview/cams/${name}.svg?token=pretend`;
const CAMERAS = { quiet: ["driveway-night", "porch-night", "garden-night", "kitchen-night"], lingering: ["driveway-lit", "porch-night", "garden-night", "kitchen-night"], away: ["driveway-day", "porch-day", "garden-day", "kitchen-day"], break_in: ["driveway-day", "porch-day", "garden-day", "kitchen-day-person"] };
const IDS = ["camera.driveway", "camera.porch", "camera.garden", "camera.kitchen"];

export const SCENES = ["quiet", "seen", "lingering", "urgent", "hold", "siren", "off", "away", "problem", "unfinished", "practice", "entry", "warning", "break_in", "stopped", "inside", "timed_out"];

const area = (id, name, kind, state, text, at, extra = {}) => ({ id, name, kind, watched: true, state, text, at, cameras: [], hand_siren: false, box: null, ...extra });

/** What the server would send for one scene. Times are in seconds. */
export function scene(name, now, extra = {}) {
  const day = ["away", "problem", "break_in", "stopped", "timed_out", "entry"].includes(name);
  const broken = ["break_in", "stopped", "timed_out"].includes(name);
  const stay = { seen: 12, lingering: 47, urgent: 131 }[name];
  const areas = [
    area("a1", "Driveway", "front", stay ? "seen" : "quiet", stay ? "Person" : "Quiet", now - (stay ?? 9000), { cameras: ["camera.driveway"], hand_siren: true }),
    area("a2", "Front door", "way_in", broken || name === "entry" ? "open" : "quiet", broken || name === "entry" ? "Open" : "Closed", now - (broken ? 70 : name === "entry" ? 13 : 7 * HOUR), { cameras: ["camera.porch"] }),
    area("a3", "Garden", "private", name === "problem" ? "fault" : "quiet", name === "problem" ? "Not answering" : "Quiet", now - (name === "problem" ? 2.75 * HOUR : 8000), { cameras: ["camera.garden"], hand_siren: name === "siren" }),
    area("a4", "Kitchen", "inside", broken ? "seen" : "quiet", broken ? "Person" : "Still", now - (broken ? 20 : 8 * HOUR), { cameras: ["camera.kitchen"] }),
    area("a5", "Hallway", "inside", broken || ["warning", "inside"].includes(name) ? "moving" : "quiet", broken || ["warning", "inside"].includes(name) ? "Movement" : "Still", now - (broken ? 60 : 5 * HOUR)),
    area("a6", "Car", "car", "locked", day ? "Not here" : "Locked", now - 6 * HOUR),
  ];
  const data = {
    now, ready: true, finished: true, mode: day ? "away" : "night", level: "quiet", since: now - 60, headline: "All quiet", detail: "Night is on. One person stayed long enough to alert you, at 02:14.",
    admin: false, tablet: false, needs_code: name !== "stopped", code_set: true, practice_until: null, countdown: null, sirens: null, hold_until: null, inside: "watching", incident: null, areas, problems: [], protected: "full", devices: 14, tested_at: now - 12 * 24 * HOUR,
  };
  const incident = (id, place, times, more = {}) => ({ id, area: place, device: "Driveway camera", started: times[0][0], count: null, first: null, second: null, can_sound: false, times: times.map(([at, text]) => ({ at, text })), ...more });
  if (stay) {
    const times = [[now - stay, "Light on, picture saved"], ...(stay > 30 ? [[now - stay + 30, "Phone and speaker told"]] : []), ...(stay > 120 ? [[now - stay + 120, "Urgent alert, lights flash"]] : [])];
    Object.assign(data, { level: name, headline: name === "urgent" ? "Still on the driveway" : "Someone is on the driveway", detail: "They came from the street. Nobody has gone out or just arrived home.", incident: incident("i1", "a1", times, { count: stay, first: 30, second: 120 }) });
  }
  const door = [[now - 70, "Front door opened"], [now - 62, "Movement in the hallway"], [now - 20, "Person in the kitchen"]];
  Object.assign(data, {
    hold: { hold_until: now + 590, headline: "You can go outside", detail: "The doors and inside are still protected." },
    siren: { headline: "Driveway siren is sounding", detail: "", sirens: { until: now + 48, area: "a1", started: now - 12 } },
    off: { mode: "off", headline: "Lookout is off", detail: "You won’t be alerted. The history still fills in.", inside: "off", protected: "off", needs_code: true },
    away: { detail: "Away is on, and everything is being watched." },
    problem: { headline: "Away, but the garden isn’t covered", detail: "Its camera stopped answering. Everything else is being watched.", devices: 14, problems: [{ id: "p1", text: "The garden camera isn’t answering.", since: now - 2.75 * HOUR }], protected: "partly" },
    unfinished: { finished: false, mode: "off", areas: [], devices: 0, tested_at: null, headline: "Lookout is off", detail: "", code_set: false },
    practice: { practice_until: now + 9 * 24 * HOUR },
    entry: { level: "entry", headline: "Front door opened", detail: "", countdown: { kind: "entry", ends: now + 32, seconds: 45 }, incident: incident("i2", "a2", [[now - 13, "Front door opened"]]) },
    warning: { level: "warning", headline: "Movement downstairs", detail: "Two sensors saw movement.", countdown: { kind: "warning", ends: now + 24, seconds: 30 }, incident: incident("i3", "a5", [[now - 20, "Movement in the hallway"], [now - 6, "Movement in the kitchen"]]) },
    break_in: { level: "break_in", headline: "Break-in at the front door", detail: "The kitchen camera can see a person.", sirens: { until: now + 161, area: null, started: now - 19 }, incident: incident("i2", "a4", door) },
    stopped: { level: "checking", headline: "Sirens stopped", detail: "Still watching. The kitchen camera can see a person.", incident: incident("i2", "a4", door, { can_sound: true }) },
    timed_out: { level: "break_in", headline: "Possible break-in", detail: "There are signs of someone inside. The sirens have stopped.", incident: incident("i2", "a4", door, { can_sound: true }) },
    inside: { level: "urgent", headline: "Look at this now", detail: "Something was noticed in the hallway. Look at the cameras.", incident: incident("i4", "a5", [[now - 95, "Movement in the kitchen"], [now - 8, "Movement in the hallway"]], { can_sound: true }) },
  }[name]);
  return Object.assign(data, extra);
}

export function pastEvents(now) {
  const e = (ago, place, key, level, text, image, long, why) => {
    const at = Math.round(now - ago * HOUR);
    return { id: `e${ago}`, at, end: long ? at + long : null, key, level, area: place, text, why: why.map(([after, words]) => ({ at: at + after, text: words })), picture: image ? `${picture(image)}&authSig=${Math.random()}` : null, practice: false };
  };
  return [
    e(11.2, "a4", "moving_inside", "quiet", "Movement in the kitchen", null, 0, [[0, "The motion sensor saw movement. Lookout was off."]]),
    e(9.7, "a1", "seen", "seen", "You came home", "driveway-home", 80, [[0, "The driveway camera saw a person."], [1, "Your phone had just arrived home, so Lookout knew it was you."], [80, "You went in through the front door."]]),
    e(9.6, "a2", "opened", "quiet", "Front door opened", null, 11, [[0, "Opened."], [11, "Closed."]]),
    e(8.9, "a1", "seen", "seen", "Someone walked past", "driveway-walk", 6, [[0, "The driveway camera saw a person. Picture saved."], [6, "They left before 30 seconds, so no alert."]]),
    e(8.2, "a5", "moving_inside", "quiet", "Movement in the hallway", null, 0, [[0, "The hallway sensor saw movement. Lookout was off."]]),
    { ...e(8.1, null, "mode", "quiet", "Turned to Night by Sam", null, 0, []), mode: "night" },
    e(4.6, "a1", "seen", "lingering", "Someone by the car", "driveway-lit", 57, [[0, "The driveway camera saw a person. Light on, picture saved."], [30, "Still there after 30 seconds. Phone and bedroom speaker told."], [57, "They left, so the 2 minute alert wasn’t needed."]]),
    e(3.5, "a5", "moving_inside", "quiet", "Movement on the landing", null, 0, [[0, "The landing sensor saw movement."], [120, "Nothing moved downstairs, so no alert."]]),
    e(2.3, "a3", "seen", "seen", "Cat in the garden", "garden-cat", 25, [[0, "The garden camera saw an animal. No alert."]]),
    e(0.6, "a2", "seen", "seen", "Someone at the front door", "porch-night-person", 14, [[0, "The front door camera saw a person. Picture saved."], [14, "They left before 30 seconds, so no alert."]]),
  ];
}

const slots = Object.fromEntries(["weather", "mode", "rate", "demand", "climate", "heating_status", "parcel", "parcel_alert", "parcel_tap", "bin", "bin_when", "bin_alert", "forecast", "rates_today", "rates_tomorrow", "cost_electricity", "cost_gas", "water_meter", "water_flow", "water_problem", "water_time", "water_camera"].map((key) => [key, null]));

export class FakeSecurity {
  constructor({ name = "quiet", dark = false, admin = false, tablet = false, house = true, security = true, empty = false, twelve = false } = {}) {
    Object.assign(this, { name, admin, tablet, house, security, empty, twelve, calls: [], fails: {}, listeners: {}, connected: true, wrong: 0 });
    const now = Date.now() / 1000;
    this.events = pastEvents(now);
    const files = CAMERAS[{ lingering: "lingering", seen: "lingering", urgent: "lingering", away: "away", problem: "away", entry: "away", break_in: "break_in", stopped: "break_in", timed_out: "break_in" }[name] ?? "quiet"];
    this.states = Object.fromEntries(IDS.map((id, i) => [id, { entity_id: id, state: name === "problem" && i === 2 ? "unavailable" : "idle", attributes: name === "problem" && i === 2 ? {} : { entity_picture: picture(files[i]), friendly_name: id }, last_changed: iso(now - 2.75 * HOUR) }]));
    this.states["person.sam"] = { entity_id: "person.sam", state: "home", attributes: { friendly_name: "Sam" }, last_changed: iso(now - HOUR) };
    this.states["sensor.demand"] = { entity_id: "sensor.demand", state: "310", attributes: { unit_of_measurement: "W" }, last_changed: iso(now) };
    this.states["sensor.kitchen"] = { entity_id: "sensor.kitchen", state: "20.5", attributes: { unit_of_measurement: "°C" }, last_changed: iso(now) };
    this.dark = dark;
    this.data = scene(name, now, { admin, tablet, ...(admin && !tablet ? { needs_code: false } : {}) });
  }

  layout() {
    return { theme: this.dark ? "dark" : "light", slots: this.empty ? slots : { ...slots, demand: "sensor.demand" }, places: [], cars: [], sections: ["status", "household", "rooms", "forecast", "energy", "water", "cars"].map((key) => ({ key, visible: true })),
      people: this.empty ? [] : [{ id: "p1", entity: "person.sam", name: "Sam", tracker: null, battery: null, charging: null }], rooms: this.empty ? [] : [{ id: "r1", name: "Kitchen", temperature: "sensor.kitchen", humidity: null, light_level: null, controls: [] }] };
  }

  get hass() {
    return { states: { ...this.states }, connected: this.connected, connection: this.connection ??= this.link(), user: { is_admin: this.admin }, config: this.config ??= { time_zone: "Europe/London", country: "GB" }, locale: this.locale ??= { language: "en-GB", time_format: this.twelve ? "12" : "24" }, themes: { darkMode: this.dark }, dockedSidebar: "docked", callWS: (message) => this.callWS(message), callService: async () => {} };
  }

  link() {
    const on = {};
    return {
      addEventListener: (type, call) => (on[type] ??= new Set()).add(call), removeEventListener: (type, call) => on[type]?.delete(call), fire: (type) => [...(on[type] ?? [])].forEach((call) => call()), count: (type) => on[type]?.size ?? 0,
      subscribeMessage: async (call, { type }) => {
        const security = type.includes("security");
        if (!(security ? this.security : this.house)) throw failure("not_ready", "House Lookout is still starting up.");
        this.listeners[type] = call;
        queueMicrotask(() => call(security ? { ...this.data, now: Date.now() / 1000 } : { layout: this.layout(), revision: 1, version: null }));
        return () => { if (this.listeners[type] === call) delete this.listeners[type]; };
      },
    };
  }

  /** Change something and tell the page, as the server would. */
  send(changes = {}) {
    Object.assign(this.data, changes);
    this.listeners["house_lookout/security/subscribe"]?.({ ...structuredClone(this.data), now: Date.now() / 1000 });
  }

  become(name) { this.send(scene(name, Date.now() / 1000, { admin: this.admin, tablet: this.tablet, needs_code: name !== "stopped" && !(this.admin && !this.tablet) })); }

  code(message) {
    if (!this.data.needs_code) return;
    if (message.code !== CODE) { this.wrong += 1; throw this.wrong > 5 ? failure("wait", "Too many tries. Wait 10 seconds.") : failure("wrong_code", "That code isn’t right."); }
  }

  async callWS(message) {
    this.calls.push(message);
    await new Promise((next) => setTimeout(next, 30));
    const kind = message.type.split("/").slice(1).join("/");
    if (this.fails[kind]) throw this.fails[kind];
    if (kind === "security/history") return { events: this.events.map((each) => ({ ...each, picture: each.picture?.replace(/authSig=.*/, `authSig=${Math.random()}`) ?? null })) };
    if (kind === "security/mode") { if (message.mode === "off") this.code(message); this.become({ off: "off", night: "quiet", away: "away" }[message.mode]); return {}; }
    if (kind === "security/press") {
      if (["its_me", "stop", "all_ok"].includes(message.press)) this.code(message);
      this.become({ its_me: "off", all_ok: "off", stop: "stopped", sound_again: "break_in", fine: "hold", going_out: "hold", hand_siren: "siren", stop_hand_siren: "quiet", alerts_on: "quiet" }[message.press]);
      return {};
    }
    if (this.setup && kind.startsWith("setup/")) return this.setup.answer(message);
    if (kind === "setup/test") return { results: [{ name: "Hall siren", ok: true, text: "Sounded for half a second." }, { name: "Sam’s phone", ok: false, text: "No answer." }] };
    return {};
  }
}

/** Stands in for Home Assistant's own camera card, with a video that really plays. */
export function fakeCards({ broken = false } = {}) {
  return async () => {
    if (broken) throw new Error("No live pictures in this preview");
    return { createCardElement: ({ entity }) => {
      const card = document.createElement("div");
      const video = Object.assign(document.createElement("video"), { muted: true, autoplay: true });
      video.style.cssText = "width:100%;height:100%;object-fit:cover;display:block";
      const canvas = Object.assign(document.createElement("canvas"), { width: 640, height: 360 });
      const image = Object.assign(new Image(), { src: window.home.states[entity].attributes.entity_picture });
      const draw = () => { if (!card.isConnected && card.shown) return; card.shown ||= card.isConnected; const pen = canvas.getContext("2d"); pen.drawImage(image, 0, 0, 640, 360); setTimeout(draw, 100); };
      draw();
      video.srcObject = canvas.captureStream(10);
      video.play().catch(() => {});
      card.append(video);
      return card;
    } };
  };
}
