// House Lookout: how warm and how humid a room was over the last 24 hours.
import { DAY, MINUTE, clock, degrees, domainOf, esc, hourMarks, num, percent, roomReading, timeOf } from "./logic.js";

const KINDS = { temperature: ["Temperature", degrees, "current_temperature"], humidity: ["Humidity", percent, "current_humidity"] };
/** One part of the line for each quarter of an hour. */
const PARTS = 96;
/** Records older than this are not worth drawing while newer ones are fetched. */
const OLD = 20 * MINUTE;

/** What a room has to show: [kind, entity]. */
export const readingsOf = (room) => Object.keys(KINDS).filter((kind) => room[kind]).map((kind) => [kind, room[kind]]);
export const shownRoom = (layout, ui) => layout.rooms.find((each) => each.id === ui.room) ?? layout.rooms[0];
export const trendKey = ([kind, id]) => `${kind}/${id}`;

/** What to ask Home Assistant for. Heating keeps its readings in its attributes, so it has to be asked for in full. */
export function trendRequests(readings, now) {
  const ids = [...new Set(readings.map(([, id]) => id))];
  return [false, true].map((full) => [full, ids.filter((id) => (domainOf(id) === "climate") === full)]).filter(([, list]) => list.length).map(([full, list]) => ({
    type: "history/history_during_period", start_time: new Date(now - DAY).toISOString(), entity_ids: list,
    include_start_time_state: true, significant_changes_only: false, minimal_response: !full, no_attributes: !full,
  }));
}

/** Each change as { time, value }. A value of null means it wasn't answering. */
export function changes(rows, [kind, id]) {
  const from = domainOf(id) === "climate" ? (row) => (["unavailable", "unknown"].includes(row.s) ? null : num(row.a?.[KINDS[kind][2]])) : (row) => num(row.s);
  return (rows ?? []).map((row) => ({ value: from(row), time: num(row.lu) !== null ? row.lu * 1000 : num(row.lc) !== null ? row.lc * 1000 : timeOf(row.last_updated) }))
    .filter((each) => each.time !== null).sort((a, b) => a.time - b.time);
}

/** The line to draw: the average of each quarter of an hour, with null where nothing is known, and the lowest and highest readings. */
export function trend(points, current, now) {
  const start = now - DAY;
  const long = DAY / PARTS;
  const line = [];
  const seen = current === null ? [] : [current];
  const all = points.filter((each) => each.time <= now);
  let at = 0;
  let held = null;
  while (at < all.length && all[at].time <= start) { held = all[at].value; at += 1; }
  if (held !== null) seen.push(held);
  for (let part = 0; part < PARTS; part += 1) {
    const end = start + (part + 1) * long;
    let from = end - long;
    let [sum, time] = [0, 0];
    const until = (to) => { if (held !== null) { sum += held * (to - from); time += to - from; } from = to; };
    while (at < all.length && all[at].time < end) {
      until(all[at].time);
      held = all[at].value;
      if (held !== null) seen.push(held);
      at += 1;
    }
    until(end);
    line.push({ time: end - long / 2, value: time ? sum / time : null });
  }
  if (!line.some((each) => each.value !== null)) return null;
  line[0].time = start;
  line.push({ time: now, value: current });
  return { start, end: now, line, low: Math.min(...seen), high: Math.max(...seen) };
}

/** The nearest part of the line to a place along it, from 0 to 1. */
export function nearest({ line, start, end }, place) {
  const time = start + Math.max(0, Math.min(1, place)) * (end - start);
  return line.filter((each) => each.value !== null).reduce((best, each) => (!best || Math.abs(each.time - time) < Math.abs(best.time - time) ? each : best), null);
}

/** Runs of known values, each drawn by itself so a gap stays a gap. */
function runs(line) {
  const found = [[]];
  for (const each of line) if (each.value !== null) found.at(-1).push(each); else if (found.at(-1).length) found.push([]);
  return found.filter((run) => run.length > 1);
}

const hours = (now, zone) => `<div class="hours q">${hourMarks(now - DAY, now, zone).filter(({ at }) => at > 0.05 && at < 0.88).map(({ at, label }) => `<span style="left:${(at * 100).toFixed(2)}%">${label}</span>`).join("")}<span class="end">Now</span></div>`;

function chart(reading, { hass, ui, now, zone }) {
  const [name, say] = KINDS[reading[0]];
  const key = trendKey(reading);
  const kept = ui.trends?.get(key);
  const fresh = kept?.points && now - kept.at < OLD;
  const found = fresh ? trend(kept.points, roomReading(hass, reading[1], reading[0]), now) : null;
  if (!found) return `<div class="chart-of"><p class="span">&nbsp;</p><div class="none q sm">${fresh ? "No history yet" : kept?.failed ? "No history right now" : ""}</div>${hours(now, zone)}</div>`;
  // A small change shouldn't look like a big one, so the chart always covers at least this much.
  const least = reading[0] === "humidity" ? 15 : hass.config?.unit_system?.temperature === "°F" ? 5 : 3;
  const reach = (Math.max(found.high - found.low, least) / 2) * 1.12;
  const top = (found.high + found.low) / 2 + reach;
  const y = (value) => ((top - value) / (2 * reach)) * 100;
  const x = (time) => ((time - found.start) / DAY) * 1000;
  const shapes = runs(found.line).map((run) => {
    const path = run.map((each, i) => `${i ? "L" : "M"}${x(each.time).toFixed(1)} ${y(each.value).toFixed(2)}`).join("");
    return `<path class="under" d="${path}L${x(run.at(-1).time).toFixed(1)} 100L${x(run[0].time).toFixed(1)} 100Z"/><path class="over" d="${path}"/>`;
  }).join("");
  const last = found.line.at(-1).value;
  const point = ui.point?.key === key ? nearest(found, ui.point.at) : null;
  const place = point && x(point.time) / 10;
  return `<div class="chart-of"><p class="span">Low <b>${say(found.low)}</b> High <b>${say(found.high)}</b></p><div class="reach" data-trend="${esc(key)}"><svg viewBox="0 0 1000 100" preserveAspectRatio="none" role="img" aria-label="${name} over the last 24 hours, from ${say(found.low)} to ${say(found.high)}">${shapes}</svg>${last === null ? "" : `<i class="dot-now" style="top:${y(last).toFixed(2)}%"></i>`}${point ? `<div class="at-time" style="left:${place.toFixed(2)}%"><b style="transform:translateX(-${Math.round(place)}%)">${clock(point.time, zone)}, ${say(point.value)}</b></div>` : ""}</div>${hours(now, zone)}</div>`;
}

/** Each number with its chart beside it. */
export function trends(room, context) {
  const readings = readingsOf(room);
  return `<div class="trends ${room.controls.length > 4 ? "" : "roomy"}" style="--across:${readings.length}">${readings.map((reading) => `<div class="trend ${reading[0]}"><div class="figure"><b>${KINDS[reading[0]][1](roomReading(context.hass, reading[1], reading[0]))}</b><span>${KINDS[reading[0]][0]}</span></div>${chart(reading, context)}</div>`).join("")}</div>`;
}
