# How House Lookout works inside

One integration, domain `house_lookout`. Two halves: **house pages** (a dashboard) and **security**. A fault in one must not stop the other.
Everything is chosen by the user. No device, name, room or place is built in. Nothing chosen means nothing done.

## 1. Files

| File | Job |
|---|---|
| `engine/types.py` | Shared types. Read it first. Don't change it without agreement |
| `engine/core.py` | `Engine`: every rule in part 2 |
| `settings.py` | Security settings: shape, checks, upgrade, link following, `to_config()` |
| `presence.py` | Who is home, from people and trackers |
| `watch.py` | Home Assistant states to engine events |
| `history.py` | Events and pictures |
| `code.py` | The code |
| `wording.py` | Every sentence for people: alerts, speech, history, buttons |
| `notify.py` | Phones and their buttons |
| `act.py` | Lights, speech, sirens, scripts, tablet screen, AI |
| `sounds/` | Supplied siren sound |
| `lookout.py` | Joins the parts. Saves and recovers |
| `messages.py` | WebSocket commands in part 5, and the picture view |
| `pages.py`, `layout.py`, `house.py`, `panel.py` | House pages, the one-time copy from Wall Panel, the sidebar page |
| `alarm_control_panel.py`, `sensor.py`, `binary_sensor.py`, `event.py`, `button.py` | Entities |
| `frontend/` | `panel.js` (shell), `views.js`, `logic.js`, `energy.js` (each day's bill), `rooms.js` (each room's last 24 hours), `edit.js` (house); `lookout.js`, `alarm.js`, `guard.js` (live data, code, cameras, tablet moves), `setup.js`, `setup-choices.js` (security); `sidebar.js` (hides Home Assistant's sidebar) |

## 2. The rules

`Engine` is plain Python, never sleeps and never reads a clock.

```python
class Engine:
    def __init__(self, config: Config, memory: dict | None, now: float): ...
    def handle(self, event: Event, now: float) -> list[Action]: ...
    def tick(
        self, now: float
    ) -> list[Action]: ...  # Safe to call at any time, any number of times.
    def wake_at(self) -> float | None: ...  # When tick() next has something to do.
    def start(
        self, now: float
    ) -> list[Action]: ...  # Once after a restart. First action is SirenOff if sirens may be on.
    def reconfigure(
        self, config: Config, now: float, devices: set[str], doors: dict[str, set[str]]
    ) -> list[Action]: ...  # devices: every name an event may use. doors: those of each area.
    def memory(self) -> dict: ...  # JSON. Enough to carry on after a restart.
    def view(self, now: float) -> dict: ...  # Part 4.
```

**Watched.** An area is watched when the mode is in `area.modes`. In Off, Seen and Opened only make Record and Snapshot, never Tell, lights, sirens or Step.

**Outside (`front`, `private`).** The first Seen starts a track: LightOn, Snapshot, Record `seen`, Step `seen`, level SEEN. Movement that isn't a person counts the same but uses twice the times. A clear shorter than `gap_seconds` doesn't stop the count. A longer one pauses it. Seen again within `resume_seconds` continues from the paused count; later starts a new one. Only seconds while seen count, plus short gaps.
- At `first`: Tell `lingering` with FINE, and HAND_SIREN if the area allows it. Speak at Night. Snapshot, Step `first`, level LINGERING.
- At `second`: Tell `still_there`, urgent, backup, speak at Night. LightFlash, Snapshot, Step `second`, level URGENT.
- Each step fires once per track. When the track ends: LightRestore, Record `left` with how long, Clear, Step `over`.
- Several outside areas seen together are one incident with separate counts. A person moving from one to another keeps the larger count.

**Hold.** For `hold_seconds`, outside areas (`front`, `private`) make no Tell, no flash and no Step beyond `seen`. Light, Snapshot and Record carry on. A hold starts on FINE, GOING_OUT, Arrived, or an Opened/Seen in a `way_in` that came from indoors (part "From indoors"). A track that is still going when the hold ends starts counting from zero. A hold never affects the car, ways in or inside. FINE also ends the outside incident in progress.

**Quieten.** The area's present track sends its first alert without speech, and its second as an ordinary alert, not urgent.

**Car.** Opened on, while watched and `CarHome` isn't False: Tell `car_opened`, urgent, speak at Night, LightFlash, Snapshot, level URGENT, at most once in 5 minutes for each car. Not during a hold that began from indoors, GOING_OUT or Arrived. (FINE does not hold the car.) Seen in a car area acts like `front`.

**Way in.** Opened on, while watched:
- *From indoors*: the last inside or upstairs movement was within 60 s, inside isn't being watched or is let off, and mode is Night. Record `went_out`, start a hold, no countdown.
- Otherwise level ENTRY: Tell `entry` with ITS_ME (phones, not urgent; speak at Night and Away), Snapshot, Step `entry`, countdown of `entry_seconds`. More doors opening doesn't restart it.
- ITS_ME ends it: mode Off, Record `welcome`.
- At the end: if any inside area was Seen since the door opened, break-in. If not: Tell `door_no_code`, urgent, level URGENT, and inside movement in the next 300 s is a break-in.
- With `signs` = 1, the end of the countdown is a break-in by itself.
A `way_in` Seen (a doorbell camera, say) acts like `front`.
A door already open when the mode is turned on is ignored until it closes. Tell `left_open` names it, not urgent.

**Inside.** At Night, inside watching has three states:
- `waiting`: from when Night turns on until inside has been still for `settle_seconds`, and there has been Upstairs movement since Night turned on (only if `has_upstairs`).
- `watching`.
- `let_off`: Upstairs movement while watching, or ITS_ME in a warning. Goes back to `watching` once inside has been still for `settle_seconds`.
In `waiting` and `let_off`, inside movement is only recorded (`moving_inside`), except after a door countdown began.
In Away it is always `watching`, starting 60 s after Away turns on.

Seen inside while `watching`, with no countdown running:
- One device: Tell `one_sign`, urgent, Snapshot, level URGENT, at most once in 10 minutes. Speak at Night. With `signs` = 1 treat as confirmed.
- A second, different device within `pair_seconds` is confirmed, unless `movers` is on and neither is a person.
- Confirmed: level WARNING, Tell `warning`, urgent, speak in both modes, ITS_ME button, for `warning_seconds`. Then break-in.
- ITS_ME in Night: let off, not Off. In Away: mode Off.
- *Just arrived*: if Arrived was within `hold_seconds`, a confirmed pair with no door gives the ENTRY countdown instead of WARNING, and at the end Tell `door_no_code`, not sirens.

**Break-in.** Level BREAK_IN. SirenOn(None, now + `siren_seconds`) if `sounders`, Tell `break_in`, urgent, backup, speak, STOP button, Snapshot every 10 s for the first minute, Record, Step `break_in`. During practice: no SirenOn, and Record `would_sirens` with practice=True. Everything else is the same.
- Sirens stop at `siren_seconds` (SirenOff, Record `sirens_timed_out`), and never start again by themselves for this incident. The level stays BREAK_IN until STOP, a mode change, or 30 minutes with nothing seen.
- STOP: SirenOff, level CHECKING, still watching. ALL_OK: mode Off. SOUND_AGAIN: sirens again for `siren_seconds`; allowed in practice, because a person asked.
- In CHECKING, new inside movement is recorded only. After 10 minutes with no answer, back to QUIET, still watching.

**Hand siren.** HAND_SIREN for an area with `hand_siren`: SirenOn(area, now + 60), Record. Works in every mode and in practice. STOP_HAND_SIREN or time ends it.

**Mode changes.** SetMode to the same mode does nothing. Any change to Off: SirenOff if sounding, end every incident, LightRestore, Clear. Changing between Night and Away ends countdowns only if they were cancelled by a person. An `automatic` SetMode is ignored while the level is ENTRY, WARNING, BREAK_IN or CHECKING. Always ModeIs and Record `mode`.

**Devices.** Device not ok: Record and Tell `fault`, not urgent, no speech, in every mode, once until it's ok again (Record `fault_over`). A device that isn't ok can't confirm anything, and what it last said is forgotten.

**After a restart.** `start()` restores mode, holds, practice and let-off. Sirens that may have been on are turned off and stay off (`SirenOff`, Record `restarted`). A countdown or warning in progress becomes Tell `restarted_during`, urgent, with no sirens. Inside starts again as it was; Away waits 60 s.

**Never.** No path sounds a siren outside by itself. No path sounds any siren in Off except HAND_SIREN. No path sounds sirens twice for an incident without a person asking.

### Changes agreed after the first tests

These replace whatever above says otherwise.

1. **Leaving.** After Away is turned on by hand, 120 s (not 60) count as leaving. Inside starts being watched after 120 s. Any door, and any car, opened in that time is recorded as leaving and starts a hold that covers the car, with no countdown and no alert.
2. **A resident coming down.** At Night, a siren never follows straight from a door if a resident may be about. When a door countdown ends with inside movement, or inside movement comes after a door with no code: if there was Upstairs movement since the door opened, or the home has no upstairs sensors, the level goes to WARNING for `warning_seconds` first, with its Tell. Otherwise, and always in Away, it is a break-in at once, as before.
3. **From indoors** at Night needs movement in an `inside` area within 60 s, or still going. Upstairs movement counts only in a home with no `inside` areas. It also makes a quiet Tell `went_out` (level QUIET, no speech, not urgent), so a door opened in the night is never only in the history.
4. **After one sign.** While a `one_sign` incident is active, Upstairs movement lets inside off as usual, but the next different device to see movement inside makes a Tell `more_inside`: urgent, spoken at Night, buttons ITS_ME and SOUND_AGAIN, once per incident. It never sounds a siren by itself, because someone is awake and may be the one moving. SOUND_AGAIN then sounds the sirens as if after a break-in, and ITS_ME ends the incident and lets inside off.
5. **Pets or a robot vacuum** (`movers`). Inside movement that isn't a person never makes `one_sign`. The first in each period of Night or Away makes a Tell `pet_or_person`: quiet, no speech, not urgent. The rest are only recorded. It still counts after a door opened with no code, and beside a person seen by another device.
6. **Alerts back on.** Press `ALERTS_ON` ends a hold now. Tracks still going count from zero.
7. Record keys: a press is recorded under its own name (`stop`, not `stopped`). `turned_off` joins an incident inside when the mode is changed to Off during it. `opened` is a door or car seen to open when nothing follows from it.
8. `view()["incident"]` also has `can_sound`: whether SOUND_AGAIN would work now.

9. **On their way down.** At Night inside isn't watched until 120 s after the last Upstairs movement. Upstairs movement after the last movement inside means a door isn't "from indoors".
10. **Coming back in.** After `went_out` at Night, the same door opening again within `hold_seconds` is that person coming back: Record `came_back`, no countdown, and inside stays let off until it has been still. Any other door is a countdown as usual.
11. **No sensor upstairs.** At Night nothing can then tell a resident from a burglar, so movement inside counts only after a door. Inside's state is `doors`: movement is recorded, never alerted, unless a door countdown is running or ended with no code. Away is unchanged.

12. **Cats taken for people.** With `movers` on, only two different devices that each see a person confirm someone inside. One of them alone still makes `one_sign`.
13. Someone may be out: going out while Lookout is Off counts for rule 10 too. While someone may be out, or was downstairs within 60 s, a door countdown gets the warning before a break-in. Coming back through a door left open gets a countdown first.
14. **A door that opens by itself.** After `door_no_code` with nothing seen inside, the same door opening again within 4 hours of that alert gives no countdown and no urgent alert. The first time makes a quiet Tell `keeps_opening`. Movement inside while it's open, or within 300 s of an opening, starts the countdown, and at Night there is a warning before the sirens. If it stands open for 300 s, an urgent Tell `stands_open` says so once. It's forgotten when the mode changes or ITS_ME is used.
15. **Stuck sensors.** An inside device that has seen someone for over 3 hours without a break (saving settings isn't one) no longer means that a door was opened from indoors. The door gets its countdown, and always a warning before the sirens, because somebody may be asleep there. `view()["blocked"]` names such devices when they keep inside from being watched at Night, and the page lists them. One that still sees somebody 2 minutes after another person went up has found someone else downstairs.
16. **New settings** say which devices and doors are still followed, and everything about the others is forgotten. A door that was open before anyone looked sends `Opened(False)` when it closes.
17. **Faults.** The parts of a device get 60 s after its first sign of life before they are judged. Alerts about devices wait 10 s, and go out as one.
18. **Automatic Away never replaces Night.** When Night ends and everyone is still out, Away comes on instead of Off, but only if nothing has moved indoors since they left. Otherwise it's Off, with the quiet Tell `everyone_out` (unless Away is only by hand).
19. **Nobody answered "Is everything OK?"** When CHECKING ends by itself, a quiet Tell `still_on` says Lookout is still on.
20. **After a restart** an urgent alert keeps looking for its phones for 3 minutes. If what was remembered can't be read, Lookout is Off and an urgent Tell `lost_track` says so. A code that was set and has gone, or can't be read, is on the page and in a quiet Tell `code_lost`.

21. **Lights.** A camera can take a change of light for movement. `LightsChanged(area)` says that Home Assistant itself has just switched one of the area's `room_lights`. While inside is `watching`, a Seen with `picture` (only movement, from a device that has a camera) in the next 15 s doesn't count. It's only recorded, as `moving_lights`, and means nothing to a door that opens. If it's still going 15 s after the lights changed, it counts from then. More lights don't put that off. It counts at once if it's a person, comes from any other kind of sensor, or comes during a countdown, within 300 s of a door with no code, or within `pair_seconds` of a sign from another device. A light switched at the wall sends nothing, because someone is there: `watch.py` tells them apart by the context of recent service calls, and when it can't tell, sends nothing.
22. **A person, a moment later.** A device that sees movement and then says it's a person is told again with `person`, and counts as a person from then. Whoever was there already as the mode was turned on still doesn't count.

**How often people may be disturbed.** In the pretend months, with upstairs sensors and everyone behaving normally: no sirens, and at most about 3 urgent alerts a month, with or without pets. Every urgent alert left over must be one a person would agree with.

## 3. Settings

Stored in `house_lookout.security`. A link to an entity is a `Ref`, exactly as in `layout.py`: `{"id": registry id or null, "entity_id": last known name}`.

```jsonc
{
  "areas": [{
    "id": "k1", "name": "Driveway", "kind": "front",      // front private car way_in inside
    "when": "both",                                         // both night away
    "people": [Ref],    // binary_sensor that means a person
    "movement": [Ref],  // binary_sensor for movement or presence
    "opens": [Ref],     // binary_sensor, lock, cover. For way_in and car
    "cameras": [Ref],   // The first is the main one
    "lights": [Ref],    // light, switch
    "room_lights": [Ref], // light, switch. For inside: can set off the camera
    "location": [Ref],  // device_tracker. For car
    "times": null,      // or {"first": 30, "second": 120}
    "hand_siren": false,
    "sirens": [Sounder] // Only for the hand siren
  }],
  "sirens": [Sounder],  // Break-in. {"id","ref": siren|switch|media_player,"volume":0-100,"sound": null or media id}
  "siren_minutes": 3,
  "night": {"phones": [device_id], "speakers": [{"ref": media_player|assist_satellite|notify, "volume": 40}]},
  "away":  {"phones": [device_id], "speakers": [...]},
  "backup": [device_id],
  "voice": Ref or null, // tts entity, for media_player speakers
  "people": [{"id": "p1", "name": "Sam", "refs": [Ref]}],  // person, device_tracker
  "night_on": {"how": "hand", "from": "22:30", "to": "06:30", "follow": null, "follow_state": "on"},  // hand time follow
  "away_on": "ask",     // ask auto hand
  "upstairs": [Ref],
  "entry_seconds": 45,
  "preset": "balanced", // relaxed balanced strict own. 60/240, 30/120, 15/60
  "first": 30, "second": 120,
  "signs": 2, "movers": false,
  "practice": {"on": true, "days": 14, "until": null},  // until is set when setup is finished
  "ai": {"on": false, "ref": null},    // ai_task entity
  "tablets": [{"id": "t1", "name": "Hall tablet", "user_id": "…", "screen": Ref or null, "battery": Ref or null,
    "wake": [Ref], "screen_off": 0, "warn": 20, "charger": Ref or null, "charge_from": 20, "charge_to": 85}],
  "shows": [{"id": "s1", "name": "Someone’s at the door", "when": Ref, "camera": Ref, "seconds": 30}],
  "tablet_return": 120,  // seconds untouched before a tablet goes back to its main page: 0 (never) 15 30 60 120 300 600
  "tablet_night": {"how": "night", "from": "22:30", "to": "06:30"},  // night time. When Lookout is a tablet's main page. Never turns Night on
  "hide_sidebar": false, // Home Assistant's own sidebar, for tablets and everyone who isn't an administrator
  "car_reminder": true, "history_days": 14,
  "wording": {},        // key: sentence, for speech the user changed
  "scripts": {},        // step: Ref of a script
  "finished": false     // Setup not finished means no mode but Off
}
```

The code is **not** in here. `code.py` keeps salt and scrypt hash in its own private file. Settings sent to a page say only `"code_set": true`.

**Presence.** One person: home if any usable ref says `home`. Out only if every ref is usable and says something else. Otherwise unknown. Usable means not unavailable or unknown, and for a GPS tracker saying *away*, seen within 2 hours. An old "home" still means home. Everyone out needs every person out for 5 minutes. No people means nobody can be out. Arrived is a change to home after at least 5 minutes out, never from a restart or a dropout.

**Watching states.** Ignore a change from or to `unavailable`, `unknown` or missing, and anything in the first 60 s after Home Assistant starts. A sensor outside that came on during that time, having been off, counts at the end of it if it's still on. A door or an inside sensor doesn't, because that could mean sirens. A device counts as failed after 3 minutes unavailable (10 after start). A sensor that is `on` when it comes back counts only after its next `off`.

## 4. What pages receive

`house_lookout/security/subscribe` sends this now and after changes, at most twice a second:

```jsonc
{
  "ready": true, "finished": true, "mode": "night", "level": "quiet", "since": 1767000000,
  "headline": "All quiet", "detail": "Nobody has stayed outside tonight.",
  "admin": true, "tablet": false,      // tablet: this account belongs to a wall tablet
  "needs_code": false,                 // whether this account needs the code to turn off or stop
  "tablet_night": false,               // whether Lookout is this tablet's main page now. Sent within 15 seconds of a chosen time
  "tablet_return": 120,                // see settings. `tabletMove` in `alarm.js` decides, `guard.js` does it
  "hide_sidebar": false,               // whether to hide Home Assistant's sidebar for this account, see `sidebar.js`
  "code_set": true,
  "practice_until": null,
  "countdown": null,                   // or {"kind": "entry"|"warning", "ends": 1767000045, "seconds": 45}
  "sirens": null,                      // or {"until": …, "area": null or area id, "started": …}
  "hold_until": null,
  "inside": "watching",                // waiting watching let_off doors off
  "incident": null,                    // or {"id","area","device","started","count","first","second","times":[{"at","key","text"}]}
  "areas": [{"id","name","kind","watched": true, "state": "quiet|seen|open|moving|locked|unlocked|away|fault",
             "text": "Closed", "at": …, "cameras": ["camera.x"], "hand_siren": true, "box": null}],
  "problems": [{"id","text","since"}],
  "protected": "full"                  // off partly full
}
```

A page counts down by itself from `ends`, using the server's time sent in each message as `now`.

Also in the page data: `devices` (how many are followed), `tested_at` (the last full test, or null), and `can_sound` in `incident`. `needs_code` is false for an account that has just stopped the sirens with the right code, until the incident is over, so nobody types it twice. History events also have `mode` when the event is a mode change. `press` also takes `alerts_on`, which anyone may send. `security/press` with `sound_again` is allowed whenever `can_sound` is true.

## 5. Messages

All start `house_lookout/`. Errors use code `not_ready`, `not_allowed`, `wrong_code`, `wait`, `invalid`, `conflict`, with a sentence a person can read.

| Command | Who | Sends | Result |
|---|---|---|---|
| `security/subscribe` | anyone signed in | | part 4 |
| `security/mode` | anyone | `mode`, `code?` | Turning on never needs a code. Turning off, or from Away to Night, does unless admin |
| `security/press` | anyone | `press`, `area?`, `code?` | `its_me`, `stop`, `all_ok` need the code unless admin. `sound_again` and `hand_siren` don't |
| `security/history` | anyone | `from`, `to` | `{"events": [{"id","at","end","key","level","area","text","why":[{"at","text"}],"picture": url or null,"practice"}]}` |
| `setup/get` | admin | | `{"revision","settings","code_set","options"}` |
| `setup/save` | admin | `revision`, `settings` | `{"revision"}` |
| `setup/code` | admin | `code` (4 to 8 numbers) | |
| `setup/test` | admin | `what`: `siren` `speaker` `phone` `light` `all`, `target?` (never `id`, which Home Assistant uses) | `{"results":[{"name","ok","text"}]}` Quiet and short |
| `setup/check` | admin | `settings` | `{"checks":[{"ok","name","text"}]}` |
| `setup/finish` | admin | | Starts practice or goes live |

`options` in `setup/get`: `{"entities": [{"id","entity_id","name","domain","device_class","area","platform"}], "phones": [{"id","name"}], "users": [{"id","name","admin"}], "voices": […]}`.

After 5 wrong codes, each further try waits: 5 s, then 10, 20, 40, up to 60. The wait is for the account that typed them, never for everyone.

Pictures: `/api/house_lookout/picture/<id>`, signed-in only, sent to pages as signed paths. Files live in `<config>/house_lookout/pictures/`, never in `www`. Oldest go first past `history_days` or 1 GB.

## 6. Wording

Short, everyday British English, in sentences a tired person understands. No jargon, no emoji, no long dashes, curly apostrophes in page text. Say what is happening, where, then what to do. A sentence never claims more than is known: "Someone is on the driveway", not "intruder". Message keys are the ones named in part 2, plus `quieter`, `everyone_out`, `welcome_home`, `car_unlocked`, `practice_over`, `low_battery`.

## 7. Working rules

- Python 3.14, ruff clean, lines to 100. `import probatio as vol`, as in the existing files. No new requirements in the manifest.
- Small, plain code. No layers for later. A comment only where the reason isn't obvious.
- One failing device call never stops the others: catch, log once, report a problem.
- Never log or send out the code, a location, or a picture.
- Tests use invented homes only. Never real names, places or entity IDs.

## Colours on the Home page

- **Heating** is coloured, and says "Heating now", only while heat is asked for. The thermostat's `hvac_action` decides. If it has none, a `current_heating_demand_percent` above 0 on the heating status or heating forecast sensor does. A high target alone never counts.
- **Using now** turns yellow, then red, above the two limits chosen on the Edit page (`limits` in the layout, in watts). It changes after 30 seconds, so a short burst is ignored.
- **The electricity rate** is green below `rate_limits.low` and red above `rate_limits.high`. Either can be null. They are in the units prices are shown in, such as pence, and may be negative. When one is set, the price charts use them instead of their usual colours.
- **Room charts** come from `history/history_during_period`, asked for every five minutes and only for the room that is open. Each point is the average of a quarter of an hour; low and high are real readings. Time when a sensor wasn't answering is left blank. A `climate` entity's readings are in its attributes, so it is asked for with them. A chart always covers at least 3° or 15%, so small changes look small.
- **Tapping a person** opens the map card with everyone else set to `focus: false`, so it only keeps that person in view.
- **The heating forecast** is shaded wherever a point of its `forecast` has a `heating_demand_percent` above 0. A forecast without that has no shading.

- **A tap on the parcel box** turns the helper in the `parcel_tap` slot on or off. It must be an `input_boolean`. With none chosen, the block can't be tapped.

## The Energy and water page

- `energy.js` has the sums and `views.js` the page. `panel.js` asks the recorder (`recorder/statistics_during_period`, open to every account): 13 past days by the hour, at most once an hour, and today by five minutes, every five minutes. Only while the page is open.
- **Today's** totals are the sensors' own states. One whose `last_reset` was yesterday hasn't started the new day, so it shows a dash.
- **A device** has only a power sensor. Its energy is average kW times the time, and its cost uses the `rate` sensor's average for that hour, then the price lists, then the day's average price.
- **The cheap share** is the money saved against the day's top price, out of the most that could be saved. It shows only when the price lists have two prices. They also decide between the plain band and the price chart.
- **The standing charge** comes from the electricity cost sensor's `standing_charge` attribute. Past days use today's.
- A day without rows is null, never zero. So is the day a sensor was first recorded, because it isn't whole.
- **Water** uses the meter's history for the last week, as the Home page does, and statistics before that.
- "Using now" is warm above the `limits`, unless the price is the cheap one.

## Wall tablets

- `tablets.py`: chargers, screens, and cameras that come up (`shows`). It works before setup is finished, and can't change an alarm.
- Pages get `showing` (tablet accounts only: `id`, `camera`, `title`, `until`) and `tablet_touches`. When that is true, the page sends `security/touched` at most every 20 seconds while it's used.
- A sensor has to go from `off` to `on`. Coming back from `unavailable` isn't a doorbell. An `event` entity counts when its time changes, and only for `ring` if it has that type.
- **Settings** is one place with three parts. Wall tablets and Lookout share a draft in `setup.js`. House pages have their own in `edit.js`, so leaving either with changes asks first.

## The tiles

- The usual way to show people (`household` in the layout: `tiles` or `clock`; `groups`, from before 1.0.5, becomes `tiles`). One each, always in the order chosen on the Edit page. `personTile` in `logic.js` gives the words.
- Someone Life360 calls driving, at 0 mph in a known place, counts as being there. Anywhere else they are "Stopped".
- Distances are in a straight line from `zone.home`. Someone who is out shows the street from Life360's `address`, without the house number.
- A battery shows at 20% or less. A bolt means charging.

## The family clock

- The other choice on the Edit page. `familyClock` in `logic.js` works out the places and every hand; the page remembers the last answer, so that hands move from where they were.
- Home is twice as wide as the others and always at the top. Driving, Out and No location are always there. Up to four more places fit: the named ones, then others as people visit them. A place that doesn't fit counts as Out, and tapping the face still gives its name.
- A hand turns the short way round. Coming home adds one whole turn. Nothing moves when nobody has, or when the device asks for less motion.
