// A pretend home for setup, and pretend answers from Home Assistant. Nothing here is real.
import { copy } from "../custom_components/house_lookout/frontend/edit.js";

const ROOMS = { drive: "Driveway", garden: "Garden", hall: "Hallway", kitchen: "Kitchen", landing: "Landing", bedroom: "Bedroom" };
// entity, name, room, device class, state
const HOME = [
  ["binary_sensor.drive_camera_person", "Driveway camera person", "drive", "occupancy", "off"], ["binary_sensor.drive_camera_motion", "Driveway camera motion", "drive", "motion", "on"],
  ["binary_sensor.drive_camera_vehicle", "Driveway camera vehicle", "drive", "occupancy", "on"], ["binary_sensor.hall_motion", "Motion", "hall", "motion", "off"], ["binary_sensor.kitchen_motion", "Motion", "kitchen", "motion", "on"],
  ["binary_sensor.landing_motion", "Landing motion", "landing", "motion", "off"], ["binary_sensor.garden_person", "Garden person", "garden", null, "off"], ["binary_sensor.kitchen_person", "Kitchen camera person", "kitchen", "occupancy", "off"],
  ["binary_sensor.front_door", "Front door", "hall", "door", "off"], ["binary_sensor.kitchen_window", "Kitchen window", "kitchen", "window", "on"], ["binary_sensor.car_doors", "Car doors", null, "door", "off"], ["binary_sensor.car_boot", "Car boot", null, "opening", "off"],
  ["binary_sensor.washer", "Washing machine", "kitchen", "running", "off"], ["binary_sensor.doorbell_person", "Doorbell person", "hall", null, "unavailable"],
  ["lock.front_door", "Front door lock", "hall", null, "locked"], ["lock.car", "Car lock", null, null, "unlocked"], ["cover.garage", "Garage", "drive", "garage", "closed"],
  ["camera.drive", "Driveway camera", "drive", null, "idle"], ["camera.garden", "Garden camera", "garden", null, "idle"], ["camera.kitchen", "Kitchen camera", "kitchen", null, "idle"],
  ["light.floodlight", "Driveway floodlight", "drive", null, "off"], ["light.porch", "Porch light", "hall", null, "on"], ["switch.path_light", "Side path light", "garden", null, "off"], ["switch.kettle", "Kettle", "kitchen", "outlet", "off"],
  ["siren.kitchen_camera", "Kitchen camera siren", "kitchen", null, "off"], ["siren.drive_camera", "Driveway camera siren", "drive", null, "off"], ["switch.old_alarm", "Old alarm box", "hall", null, "off"],
  ["media_player.bedroom", "Bedroom speaker", "bedroom", "speaker", "idle"], ["media_player.tv", "Living room TV", null, "tv", "off"], ["assist_satellite.landing", "Landing voice", "landing", null, "idle"], ["notify.kitchen_speak", "Kitchen display speak", "kitchen", null, "unknown"], ["notify.sams_phone", "Sam’s phone", null, null, "unknown"],
  ["tts.home", "Home voice", null, null, "unknown"], ["person.sam", "Sam", null, null, "home"], ["person.alex", "Alex", null, null, "not_home"], ["device_tracker.sam_app", "Sam’s phone app", null, null, "home"], ["device_tracker.sam_circle", "Sam’s location circle", null, null, "home"], ["device_tracker.alex_app", "Alex’s phone app", null, null, "Work"], ["device_tracker.car", "Car location", null, null, "home"],
  ["input_boolean.bedtime", "Bedtime", null, null, "off"], ["input_select.house_mode", "House mode", null, null, "Day", { options: ["Day", "Evening", "Night"] }], ["switch.tablet_screen", "Hall tablet screen", "hall", null, "on"], ["switch.tablet_screensaver", "Hall tablet screensaver", "hall", null, "off"], ["sensor.tablet_battery", "Hall tablet battery", "hall", "battery", "81", { unit_of_measurement: "%" }], ["switch.tablet_charger", "Hall tablet charger", "hall", "outlet", "off"], ["binary_sensor.doorbell_visitor", "Front doorbell visitor", "hall", null, "off"],
  ["ai_task.pictures", "Picture helper", null, null, "unknown"], ["script.close_curtains", "Close the curtains", null, null, "off"], ["scene.evening", "Evening", null, null, "2026-12-27T18:00:00"],
];

export const blank = () => ({
  areas: [], sirens: [], siren_minutes: 3, night: { phones: [], speakers: [] }, away: { phones: [], speakers: [] }, backup: [], voice: null, people: [],
  night_on: { how: "hand", from: "22:30", to: "06:30", follow: null, follow_state: "on" }, away_on: "ask", upstairs: [], entry_seconds: 45, preset: "balanced", first: 30, second: 120, signs: 2, movers: false,
  practice: { on: true, days: 14, until: null }, ai: { on: false, ref: null }, tablets: [], shows: [], tablet_return: 120, tablet_night: { how: "night", from: "22:30", to: "06:30" }, hide_sidebar: false, car_reminder: true, history_days: 14, wording: {}, scripts: {}, finished: false,
});

export const ref = (id) => ({ id: `reg-${id.replace(".", "-")}`, entity_id: id });
const area = (id, name, kind, rest) => ({ id, name, kind, when: "both", people: [], movement: [], opens: [], cameras: [], lights: [], room_lights: [], location: [], times: null, hand_siren: false, sirens: [], ...rest });
export const full = () => ({
  ...blank(),
  areas: [
    area("a1", "Driveway", "front", { people: [ref("binary_sensor.drive_camera_person")], cameras: [ref("camera.drive")], lights: [ref("light.floodlight")], hand_siren: true, sirens: [{ id: "s1", ref: ref("siren.drive_camera"), volume: 80, sound: null }] }),
    area("a2", "Car", "car", { opens: [ref("binary_sensor.car_doors"), ref("binary_sensor.car_boot"), ref("lock.car")], location: [ref("device_tracker.car")] }),
    area("a3", "Front door", "way_in", { opens: [ref("binary_sensor.front_door")], people: [ref("binary_sensor.doorbell_person")] }),
    area("a4", "Hallway", "inside", { movement: [ref("binary_sensor.hall_motion")] }),
    area("a5", "Kitchen", "inside", { movement: [ref("binary_sensor.kitchen_motion")], cameras: [ref("camera.kitchen")] }),
  ],
  sirens: [{ id: "s2", ref: ref("siren.kitchen_camera"), volume: 80, sound: null }, { id: "s3", ref: ref("media_player.bedroom"), volume: 80, sound: null }],
  night: { phones: ["phone1"], speakers: [{ ref: ref("media_player.bedroom"), volume: 40 }] }, away: { phones: ["phone1", "phone2"], speakers: [] }, voice: ref("tts.home"),
  people: [{ id: "p1", name: "Sam", refs: [ref("device_tracker.sam_app"), ref("device_tracker.sam_circle")] }, { id: "p2", name: "Alex", refs: [ref("device_tracker.alex_app")] }],
  night_on: { how: "time", from: "22:30", to: "06:30", follow: null, follow_state: "on" }, upstairs: [ref("binary_sensor.landing_motion")],
  tablets: [{ id: "t1", name: "Hall tablet", user_id: "user2", screen: ref("switch.tablet_screen"), battery: ref("sensor.tablet_battery"), wake: [], screen_off: 0, warn: 20, charger: null, charge_from: 20, charge_to: 85 }],
});

export class FakeSetup {
  constructor({ settings = blank(), only = null, codeSet = false, checks = null, dark = false } = {}) {
    this.settings = settings;
    this.revision = 1;
    this.codeSet = codeSet;
    this.checks = checks;
    this.sent = [];
    const home = HOME.filter(([id]) => !only || only.includes(id));
    this.options = {
      entities: home.map(([id, name, room, deviceClass]) => ({ id: ref(id).id, entity_id: id, name, domain: id.split(".")[0], device_class: deviceClass, area: ROOMS[room] ?? null, platform: "pretend" })),
      phones: only ? [{ id: "phone1", name: "Sam’s phone" }] : [{ id: "phone1", name: "Sam’s phone" }, { id: "phone2", name: "Alex’s phone" }, { id: "phone3", name: "Next door’s phone" }],
      users: [{ id: "user1", name: "Sam", admin: true }, { id: "user2", name: "Hall tablet", admin: false }], voices: [],
    };
    const states = Object.fromEntries(home.map(([id, name, , deviceClass, state, attributes]) => [id, { entity_id: id, state, attributes: { friendly_name: name, ...(deviceClass ? { device_class: deviceClass } : {}), ...attributes } }]));
    this.hass = { states, connected: true, user: { is_admin: true }, config: { time_zone: "Europe/London" }, themes: { darkMode: dark }, callWS: (message) => this.answer(message) };
  }

  async answer({ type, ...data }) {
    this.sent.push({ type, ...copy(data) });
    const fail = (code, message) => { throw Object.assign(new Error(message), { code, message }); };
    if (this.failing?.[type]) fail(...this.failing[type]);
    if (type === "house_lookout/setup/get") return copy({ revision: this.revision, settings: this.settings, code_set: this.codeSet, options: this.options });
    if (type === "house_lookout/setup/save") {
      if (data.revision !== this.revision) fail("conflict", "Someone else changed this.");
      this.settings = copy(data.settings);
      return { revision: ++this.revision };
    }
    if (type === "house_lookout/setup/code") { this.codeSet = true; return {}; }
    if (type === "house_lookout/setup/test") return { results: data.what === "all" ? [{ name: "Kitchen camera siren", ok: true, text: "Played quietly." }, { name: "Alex’s phone", ok: false, text: "It didn’t answer." }] : [{ name: "It", ok: true, text: data.what === "phone" ? "Sent a test alert." : "Played quietly." }] };
    if (type === "house_lookout/setup/check") return { checks: this.checks ?? [
      { ok: true, name: "5 areas, 11 devices, all answering", text: "Lookout keeps checking, and tells you if one stops." }, { ok: true, name: "Two signs are possible inside", text: "The front door, hallway and kitchen can confirm a break-in together." },
      { ok: false, name: "No siren chosen for the car", text: "You would still get an urgent alert." }, { ok: false, name: "Alex can’t be located", text: "Their location is old." }, { ok: true, name: "Both phones can be reached", text: "" }] };
    if (type === "house_lookout/setup/finish") { this.settings.finished = true; if (this.settings.practice.on) this.settings.practice.until = Math.floor(Date.now() / 1000) + this.settings.practice.days * 86400; this.revision++; return {}; }
    return fail("unknown_command", "Unknown command");
  }
}
