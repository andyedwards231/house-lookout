// House Lookout: the alarm screens, the keypad, and when a wall tablet changes page by itself. Markup and decisions only.
import { clock, esc } from "./logic.js";

export const HOLD_TIME = 1500;
export const CODE_IDLE = 30_000; // Typed numbers don't wait on a screen for the next person.
export const LEAST = 4;
export const MOST = 8;
const DONE_TIME = 6000;

const ALARMS = ["entry", "warning", "break_in", "checking"];
export const alarming = (data) => ALARMS.includes(data?.level);
/** One stage of one alarm. Putting a screen aside lasts only until this changes. */
export const alarmKey = (data) => (alarming(data) ? `${data.level}:${data.incident?.id ?? data.since}` : null);

/** Whole seconds until a moment, never below zero. Both are in seconds. */
export const left = (until, server) => Math.max(0, Math.ceil(until - server));

/** "47 seconds", "2 minutes", and "1 min 13 s" when there are both. */
export function lasting(value) {
  const seconds = Math.max(0, Math.floor(value));
  if (seconds < 60) return `${seconds} second${seconds === 1 ? "" : "s"}`;
  const [minutes, rest] = [Math.floor(seconds / 60), seconds % 60];
  if (minutes >= 60) return `${Math.floor(minutes / 60)} hour${minutes >= 120 ? "s" : ""}${minutes % 60 ? ` ${minutes % 60} min` : ""}`;
  return rest ? `${minutes}\u00a0min\u00a0${rest}\u00a0s` : `${minutes} minute${minutes === 1 ? "" : "s"}`;
}

export const needsCode = (data) => Boolean(data?.needs_code && data.code_set);
const MODES = { off: "Off", night: "Night", away: "Away" };
export const modeName = (mode) => MODES[mode] ?? "Lookout";

/** Whether the keypad was opened from the page, not by an alarm. */
export const boxed = (code) => Boolean(code?.mode || code?.press);

/** What the code would do now. Typed numbers are kept if a countdown becomes a break-in. */
export function purpose(data, code) {
  if (code?.mode) return { mode: code.mode };
  if (code?.press) return { press: code.press };
  return { press: { entry: "its_me", warning: "its_me", break_in: "stop", checking: "all_ok" }[data?.level] ?? null };
}

function question(data, code) {
  if (code.mode === "off") return `Enter your code to turn ${modeName(data.mode)} off`;
  if (code.mode) return `Enter your code to change to ${modeName(code.mode)}`;
  if (code.press) return "Enter your code to end this alert";
  if (data.level === "break_in") return data.sirens ? "Enter your code to stop the sirens" : "Enter your code to stop the alarm";
  return data.level === "checking" ? "Enter your code to turn Lookout off" : "Enter your code";
}

/* ---------- The keypad ---------- */

/** The markup only ever holds how many numbers were typed, never which. */
export function keypad(data, code) {
  const { count, error, busy } = code;
  const key = (name, value, label = name) => `<button type="button" class="key ${name.length > 1 ? "word" : ""}" data-do="digit" data-value="${value}" aria-label="${label}">${name}</button>`;
  return `<div class="pad"><div class="ask"><h2 class="${error ? "wrong" : ""}" aria-live="polite">${esc(error || question(data, code))}</h2>
    <div class="dots" role="img" aria-label="${count} number${count === 1 ? "" : "s"} entered">${Array.from({ length: Math.max(LEAST, count) }, (_, i) => `<i class="${i < count ? "in" : ""}"></i>`).join("")}</div></div>
    <div class="keys">${[..."123456789"].map((n) => key(n, n)).join("")}${key("Clear", "clear")}${key("0", "0")}${key("Delete", "delete", "Delete last number")}</div>
    <button type="button" class="ok" data-do="send_code" ${count < LEAST || busy ? "disabled" : ""}>${busy ? "Checking…" : "OK"}</button></div>`;
}

/** Sirens that are quiet now but could sound. Always asks first. */
export function soundSirens(data, guard, tone = "hot") {
  if (!data.incident?.can_sound || data.sirens) return "";
  if (guard.sure !== "sound_again") return `<button type="button" class="btn ${tone}" data-do="sure" data-value="sound_again" ${guard.busy ? "disabled" : ""}>Sound the sirens</button>`;
  return `<span class="ask-siren" role="group" aria-label="Sirens"><b>Sound the sirens?</b><button type="button" class="btn hot" data-do="press" data-value="sound_again" ${guard.busy ? "disabled" : ""}>Yes, sound them</button><button type="button" class="btn plain" data-do="unsure">No</button></span>`;
}

/** Someone who doesn't need the code still has to mean it. */
function confirm(data, guard) {
  const { press } = purpose(data);
  const [name, sure] = {
    its_me: data.mode === "away" || data.level === "entry" ? ["It’s me, turn Lookout off", "Turn Lookout off?"] : ["It’s me", "Is it you or your family?"],
    stop: data.sirens ? ["Stop the sirens", "Stop the sirens?"] : ["Stop the alarm", "Stop the alarm?"],
  }[press];
  if (guard.sure !== press) return `<div class="choice"><h2>Is this you?</h2><p>You don’t need the code on this account.</p><button type="button" class="yes" data-do="sure" data-value="${press}">${name}</button></div>`;
  return `<div class="choice"><h2>${sure}</h2><p>Only do this if you know it’s safe.</p><button type="button" class="yes" data-do="press" data-value="${press}" ${guard.busy ? "disabled" : ""}>${guard.busy ? "One moment…" : press === "stop" ? "Yes, stop" : "Yes, it’s me"}</button><button type="button" class="other" data-do="unsure">No, go back</button></div>`;
}

function checking(data, guard) {
  return `<div class="choice"><h2>Is everything OK?</h2><p>${modeName(data.mode)} stays on until you turn it off here.</p>
    <button type="button" class="yes" data-do="all_ok" ${guard.busy ? "disabled" : ""}>Yes, turn Lookout off</button>
    ${data.incident?.can_sound ? `<button type="button" class="no" data-do="press" data-value="sound_again" ${guard.busy ? "disabled" : ""}>No, sound the sirens</button>` : ""}</div>`;
}

/* ---------- The screen ---------- */

/** What fills the screen: an alarm, the words after a right code, or nothing. */
export function alarmStage(data, guard) {
  if (guard.done && (!alarming(data) || alarmKey(data) === guard.done.key)) return "done";
  return alarming(data) && guard.aside !== alarmKey(data) ? data.level : null;
}

/** Putting it aside is for phones and computers, or for any screen that has lost touch. */
export const canPutAside = (data, guard) => !data.tablet || !guard.live;

function words(data, guard, server) {
  if (!guard.live) return "Lost touch, so this may be out of date. Sirens may still be sounding.";
  if (data.level === "entry") return `${data.detail} ${needsCode(data) ? "Enter your code if it’s you." : "Is it you?"}`.trim();
  if (data.sirens) return `Sirens are sounding. They stop in ${lasting(left(data.sirens.until, server))}.`;
  if (data.level === "break_in" && data.practice_until > server) return `${data.detail} Lookout is practising, so the sirens haven’t sounded.`;
  return data.detail;
}

export function alarmView({ guard, server, zone }, picture) {
  const { data } = guard;
  const stage = data && alarmStage(data, guard);
  if (!stage) return "";
  if (stage === "done") {
    return `<div class="alarm done" role="dialog" aria-label="Lookout is off" tabindex="-1"><div class="told"><div><h1>${guard.done.home ? "Welcome home" : "Lookout is off"}</h1><p>${guard.done.code ? "Your code turned Lookout off." : "You turned Lookout off."}</p></div><p>This screen goes back by itself in a few seconds.</p></div>
      <div class="panel"><div class="choice"><h2>Lookout is off</h2><button type="button" class="other" data-do="back_on" data-value="${esc(guard.done.mode)}">Turn it back on</button><button type="button" class="other" data-do="finish">Go back now</button></div></div></div>`;
  }
  const sub = words(data, guard, server);
  const count = data.countdown && ["entry", "warning"].includes(stage) ? left(data.countdown.ends, server) : null;
  const what = needsCode(data) ? "enter your code" : "say it’s you";
  const middle = count === null ? "" : count > 0 || !guard.live
    ? `<div class="count"><div role="timer" aria-label="${count} seconds left"><b>${count}</b><span>${count === 1 ? "second" : "seconds"} to<br>${what}</span></div><div class="time" aria-hidden="true"><i style="width:${Math.min(100, (count / data.countdown.seconds) * 100).toFixed(1)}%"></i></div></div>`
    : '<div class="count"><div><span>Time is up.</span></div></div>';
  // The signs come first. The heading says already what they came to.
  const times = (data.incident?.times ?? []).filter((each) => stage !== "break_in" || !["break_in", "sirens", "would_sirens"].includes(each.key)).slice(-3);
  const steps = count === null && times.length ? `<div class="steps">${times.map((each) => `<span><b>${clock(each.at * 1000, zone)}</b>${esc(each.text)}</span>`).join("")}</div>` : "";
  const sound = stage === "break_in" && guard.live ? soundSirens(data, guard, "plain") : "";
  const panel = stage === "checking" && !(guard.code && needsCode(data)) ? checking(data, guard) : needsCode(data) ? `${keypad(data, guard.code ?? { count: 0 })}${stage === "checking" ? '<button type="button" class="other slim" data-do="cancel_code">Go back</button>' : ""}` : confirm(data, guard);
  return `<div class="alarm ${stage}" role="dialog" aria-label="Lookout alarm" tabindex="-1">
    <div class="told ${sound ? "asks" : ""}"><div class="said"><div><h1>${esc(data.headline)}</h1><p>${esc(sub)}</p></div>${canPutAside(data, guard) ? '<button type="button" class="aside" data-do="aside">Put aside</button>' : ""}</div>${middle}${count === null ? picture : ""}${steps}${sound}</div>
    <div class="panel">${panel}</div></div>`;
}

/** Said once by a screen reader for each stage. The seconds are never read out. */
export const announce = ({ guard }) => {
  const stage = guard.data && alarmStage(guard.data, guard);
  return stage && stage !== "done" ? `${guard.data.headline}${/[.?]$/.test(guard.data.headline) ? "" : "."} ${stage === "checking" ? "" : needsCode(guard.data) ? `${question(guard.data, {})}.` : "Say if it is you."}${guard.live ? "" : " Lost touch with Home Assistant."}` : "";
};

/** The way back to an alarm that was put aside, on every page. */
export function asideView({ guard }) {
  if (!alarming(guard.data) || guard.aside !== alarmKey(guard.data)) return "";
  return `<button type="button" class="recall ${guard.data.level}" data-do="recall"><b>${esc(guard.data.headline)}</b><span>Open</span></button>`;
}

/** A camera that comes up by itself, such as when the doorbell rings. An alarm always comes before it. */
export const visiting = ({ guard }) => (guard.live && guard.data?.showing && guard.shut !== guard.data.showing.id ? guard.data.showing : null);

export const visitorView = (show, picture) => `<div class="visitor" role="dialog" aria-label="${esc(show.title)}" tabindex="-1"><div class="says"><h1>${esc(show.title)}</h1><button type="button" data-do="shut" data-value="${esc(show.id)}">Close</button></div>${picture}</div>`;

export const doneOver = (done, now) => !done || now - done.at >= DONE_TIME;

/* ---------- Wall tablets ---------- */

const SETTLE = 5000; // Nobody has touched it for this long.

/**
 * Which page a wall tablet should go to, and how long to wait before asking again.
 * `go` is a page it still owes a move to, from night starting or ending. `home` is the first page.
 * `back` is how long it may be left on any other page, or 0 for as long as anyone likes. Times are in milliseconds.
 */
export function tabletMove({ tablet, night, go, home, back, tab, down, idle, busy }) {
  if (!tablet) return {};
  const wanted = go ?? (night ? "lookout" : home);
  if (tab === wanted) return go ? { tab } : {};
  if (!go && !back) return {};
  const wait = (go ? SETTLE : back) - idle;
  if (down || busy || wait > 0) return { wait: Math.max(1000, wait) };
  return { tab: wanted };
}
