"""Every sentence for people: alerts, speech, history and buttons.

Read by someone who has just woken up, so a sentence says what is happening, where, and
what to do, and never claims more than is known. Nothing here imports Home Assistant.

What a sentence may use from an action's params, all optional:
  name, device, door   A device's own name. An entity ID is never shown.
  names                Several device names.
  by, who              A person's name.
  seconds, count       How long, in seconds. first, second and minutes work too.
  after_door           True when a warning follows a door opened with no code.
  person               False when it is movement and not known to be a person.
  sirens               True only when sirens really are sounding.
  mode, level, look    look is the AI's plain description.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from dataclasses import dataclass
from typing import Any

from .engine.types import Area, Kind, Level, Mode, Press

# What a user may put in their own words, for speech. "{area}" in one is the area's name.
OWN_KEYS = ("lingering", "still_there", "car_opened", "entry", "one_sign", "warning", "break_in")
_LONGEST = 300

MODES = {Mode.OFF: "Off", Mode.NIGHT: "Night", Mode.AWAY: "Away"}

BUTTONS = {
    Press.FINE: "It’s fine",
    Press.GOING_OUT: "I’m going outside",
    Press.ITS_ME: "It’s me",
    Press.STOP: "Stop the alarm",
    Press.ALL_OK: "Everything’s OK, turn off",
    Press.SOUND_AGAIN: "Sound the sirens",
    Press.HAND_SIREN: "Sound the siren",
    Press.STOP_HAND_SIREN: "Stop the siren",
    Press.ALERTS_ON: "Start alerts again",
}
OPEN_BUTTON = "Open Lookout"


@dataclass(frozen=True, slots=True)
class Words:
    """One message. Speech is empty when there is nothing to say aloud."""

    title: str
    message: str
    speech: str = ""


# Title, message, speech.
_MESSAGES: dict[str, tuple[str, str, str]] = {
    "lingering": (
        "{Someone} {place}",
        "{They} been there for {time}. Look at the camera, or tap “It’s fine”.",
        "{Someone} {place}, and {they} been there for {time}.",
    ),
    "still_there": (
        "{Still} {place}",
        "{They} been there for {time}. Look at the camera now.",
        "{Still} {place}. {They} been there for {time}.",
    ),
    "quieter": (
        "Probably next door",
        "Something moved {place}, but it looks like it was next door. You don’t need to do "
        "anything.",
        "",
    ),
    "car_opened": (
        "{Area} was opened",
        "{Area} was opened or unlocked just now. If it wasn’t you, look at the camera.",
        "{Area} was opened just now. If it wasn’t you, look at the camera.",
    ),
    "car_unlocked": (
        "{Area} is unlocked",
        "{Area} isn’t locked. Lock it before you go to bed.",
        "{Area} isn’t locked.",
    ),
    "entry": (
        "{Name} opened",
        "If it’s you, put in your code {soon}. If it isn’t, look at the camera.",
        "{Name} has opened. Please put in your code {soon}.",
    ),
    "door_no_code": (
        "{Name} opened, and no code",
        "Nobody put in the code. Check the cameras now.",
        "{Name} was opened and nobody put in the code. Check the cameras now.",
    ),
    "keeps_opening": (
        "{Name} keeps opening",
        "Nobody has come in, so it may not be shut properly. Lookout won’t tell you each time, "
        "but it will if something moves inside.",
        "",
    ),
    "stands_open": (
        "{Name} is standing open",
        "It has been open for 5 minutes, and nobody has been seen. Check the cameras, then shut it.",
        "{Name} is standing open. Check the cameras before you go to shut it.",
    ),
    # Someone who just came home was seen inside, and no door was noticed.
    "entry_inside": (
        "Movement {place}",
        "If it’s you, put in your code {soon}. If it isn’t, look at the camera.",
        "There is movement {place}. Please put in your code {soon}.",
    ),
    "door_no_code_inside": (
        "Movement {place}, and no code",
        "Nobody put in the code. Check the cameras now.",
        "There was movement {place} and nobody put in the code. Check the cameras now.",
    ),
    "went_out": (
        "{Name} opened",
        "There was movement indoors just before, so Lookout thinks someone went out. If nobody "
        "did, look at the camera.",
        "",
    ),
    "left_open": (
        "{Name} {is} open",
        "Lookout was turned on while {it} {was} open. {It} will be watched once {it} {is} closed.",
        "{Name} {is} still open.",
    ),
    "one_sign": (
        "Movement {place}",
        "One sensor noticed something. It may be nothing. Look at the camera, or listen before "
        "you go to check.",
        "There is movement {place}. It may be nothing. Please check your phone.",
    ),
    "warning": (
        "Movement inside",
        "More than one sensor has noticed movement. If it’s you, put in your code {soon}.",
        "There is movement inside. If it’s you, put in your code {soon}.",
    ),
    "warning_door": (
        "{Name} opened, and no code",
        "Nobody has put in the code. If it’s you, put it in {soon}.",
        "A door was opened and nobody put in the code. If it’s you, put it in {soon}.",
    ),
    "more_inside": (
        "More movement {place}",
        "Another sensor noticed it. If it’s one of you, tap “It’s me”. If it isn’t, stay where "
        "you are. You can sound the sirens.",
        "There is more movement {place}. If it isn’t one of you, stay where you are and check "
        "your phone.",
    ),
    "pet_or_person": (
        "Movement {place}",
        "It may be a pet or a robot vacuum. Look at the camera if you’re not sure. More like "
        "this will only be in the history.",
        "",
    ),
    "break_in": (
        "Possible break-in",
        "There are signs of someone {inside}.{sirens} Stay safe, look at the cameras, "
        "and call the police if you need them.",
        "Possible break-in. There are signs of someone {inside}. Stay where you are, "
        "and check your phone.",
    ),
    "hand_siren": (
        "The siren is on",
        "{By} turned on the siren {place}. It stops by itself after a minute.",
        "",
    ),
    "fault": (
        "{Name} {isnt} working",
        "{It} {has} stopped answering, so Lookout can’t use {them}. Check the {batteries} and the "
        "connection.",
        "",
    ),
    "low_battery": (
        "Low battery: {name}",
        "Change or charge the battery soon, so Lookout can keep using it.",
        "",
    ),
    "restarted_during": (
        "Home Assistant restarted during an alert",
        "Something had been noticed{where} just before it restarted. The sirens are off. Check "
        "the cameras now.",
        "Lookout restarted during an alert. Please check your phone.",
    ),
    "lost_track": (
        "Lookout was turned off",
        "It couldn’t read what it remembered after a restart. Open Lookout and turn it on again.",
        "",
    ),
    "code_lost": (
        "Lookout’s code has been lost",
        "Only an administrator can turn Lookout off or stop an alarm now. Open Setup and set a "
        "new code.",
        "",
    ),
    "still_on": (
        "Lookout is still on",
        "Nobody said if everything is OK. If you’re in, turn it off, or moving around may sound "
        "the sirens again.",
        "",
    ),
    "everyone_out": (
        "Everyone is out",
        "Lookout isn’t set to Away. Tap to turn it on.",
        "",
    ),
    "welcome_home": (
        "Welcome home{who}",
        "Lookout is still on. Put in your code when you go in.",
        "Welcome home{who}.",
    ),
    "practice_over": (
        "Practice has finished",
        "From now on the sirens will sound for a break-in. Look at the history first if there "
        "were any false alarms.",
        "",
    ),
}

# One line each, for the history.
_HISTORY: dict[str, str] = {
    "seen": "{Someone} {place}",
    "lingering": "{Someone} {place} for {time}. First alert sent",
    "still_there": "{Still} {place} after {time}. Urgent alert sent",
    "left": "Nobody {place} now. It lasted {time}",
    "quieter": "Movement {place}, probably next door",
    "car_opened": "{Area} was opened or unlocked",
    "car_unlocked": "{Area} was left unlocked",
    "entry": "{Name} opened. Waiting for the code",
    "entry_inside": "Movement {place}. Waiting for the code",
    "door_no_code": "{Name} opened and no code was put in",
    "door_no_code_inside": "Movement {place} and no code was put in",
    "keeps_opening": "{Name} opened again, and nobody was seen",
    "stands_open": "{Name} was standing open",
    "opened": "{Name} opened",
    "went_out": "{Name} opened from inside. Someone went out",
    "came_back": "{Name} opened again. Someone came back in",
    "went_out_car": "{Area} was opened as someone was leaving",
    "welcome": "Code accepted{by}. Lookout turned off",
    "left_open": "{Name} {was} already open",
    "one_sign": "One sensor noticed movement {place}",
    "warning": "More than one sensor noticed movement inside",
    "warning_door": "{Name} opened with no code. Last warning before the sirens",
    "more_inside": "Another sensor noticed movement {place}",
    "pet_or_person": "Movement {place}, maybe a pet or a robot vacuum",
    "moving_inside": "Movement {place}",
    "moving_lights": "Movement {place}, just after the lights changed",
    "break_in": "Possible break-in{where}",
    "would_sirens": "Practice: the sirens would have sounded",
    "sirens": "Sirens turned on",
    "sirens_timed_out": "Sirens stopped after their set time",
    "hand_siren": "Siren {place} turned on{by}",
    "stop_hand_siren": "Siren turned off{by}",
    "stop": "Alarm stopped{by}",
    "all_ok": "“Everything’s OK” was used{by}",
    "turned_off": "Lookout was turned off{by}",
    "sound_again": "Sirens turned on{by}",
    "its_me": "“It’s me” was used{by}",
    "fine": "“It’s fine” was used{by}",
    "going_out": "“I’m going outside” was used{by}",
    "alerts_on": "“Start alerts again” was used{by}",
    "mode": "Turned to {mode}{by}",
    "fault": "{Name} stopped working",
    "fault_over": "{Name} is working again",
    "low_battery": "Low battery: {name}",
    "restarted": "Home Assistant restarted, so the sirens were turned off",
    "restarted_during": "Home Assistant restarted during an alert",
    "everyone_out": "Everyone is out",
    "welcome_home": "Welcome home{who}",
    "arrived": "Someone came home",
    "practice_over": "Practice finished",
}

# What stands in when an action brings no name for a device.
_NAMELESS = dict.fromkeys(
    ("entry", "door_no_code", "keeps_opening", "stands_open", "left_open", "went_out", "came_back"),
    "A door",
)

_INSIDE = {"one_sign", "moving_inside", "moving_lights", "more_inside", "pet_or_person"}
_ON = {
    "driveway", "drive", "path", "patio", "porch", "balcony", "terrace", "decking", "deck",
    "roof", "landing", "stairs", "lawn", "pavement", "street", "road", "veranda",
}  # fmt: skip
_IN = {
    "garden", "yard", "garage", "shed", "kitchen", "hall", "hallway", "lounge", "room",
    "bedroom", "bathroom", "office", "study", "conservatory", "cellar", "basement", "loft",
    "attic", "alley", "passage", "porchway", "greenhouse", "workshop", "utility", "dining",
    "living", "carport", "field", "annexe", "house",
}  # fmt: skip
_ENTITY = re.compile(r"[a-z0-9_]+\.[a-z0-9_]+")


def named(params: Mapping[str, Any], name_of: Callable[[str], str | None]) -> dict[str, Any]:
    """Swap entity IDs in params for the names people know."""

    def swap(value: Any) -> Any:
        if isinstance(value, str) and _ENTITY.fullmatch(value):
            return name_of(value)
        if isinstance(value, (list, tuple, set, frozenset)):
            return [swap(each) for each in value]
        return value

    return {key: swap(value) for key, value in params.items()}


def the(name: str) -> str:
    """Put an area's name in the middle of a sentence: "Front door" gives "the front door"."""
    first = name.split()[0] if name.split() else ""
    if first.lower() in ("the", "my", "our"):
        return first.lower() + name[len(first) :]
    if first.endswith(("'s", "’s", "s'", "s’")):
        return name
    if first.isupper() and len(first) > 1:
        return f"the {name}"
    return f"the {name[:1].lower()}{name[1:]}"


def place(area: Area) -> str:
    """Say where: "on the driveway", "in the back garden", "by the front door"."""
    words = re.findall(r"\w+", area.name.lower())
    last = words[-1] if words else ""
    if last in _ON:
        word = "on"
    elif last in _IN or area.kind is Kind.INSIDE:
        word = "in"
    else:
        word = "by"
    return f"{word} {the(area.name)}" if words else ""


def how_long(seconds: float) -> str:
    """Say a time the way people do."""
    seconds = max(0, round(seconds))
    if seconds < 60 or (seconds < 120 and seconds % 60):
        return _count(seconds, "second")
    if seconds < 3600:
        return _count(round(seconds / 60), "minute")
    hours, minutes = divmod(round(seconds / 60), 60)
    return _count(hours, "hour") + (f" {_count(minutes, 'minute')}" if minutes else "")


def _variant(key: str, params: Mapping[str, Any], area: Area | None) -> str:
    """Don't speak of a door when there was only movement inside, or the other way round."""
    if key == "warning" and params.get("after_door") is True:
        return "warning_door"
    if key == "went_out" and area and area.kind is Kind.CAR:
        return "went_out_car"
    if key in ("entry", "door_no_code") and area and area.kind is Kind.INSIDE:
        return f"{key}_inside"
    return key


def _count(number: int, what: str) -> str:
    return f"{number} {what}{'' if number == 1 else 's'}"


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _text(params: Mapping[str, Any], *keys: str) -> str:
    """Give the first of these that a person could read."""
    for key in keys:
        value = params.get(key)
        names = value if isinstance(value, (list, tuple)) else [value]
        found = [
            " ".join(each.split())
            for each in names
            if isinstance(each, str) and each.strip() and not _ENTITY.fullmatch(each)
        ]
        if found:
            return _listed(found)
    return ""


def _listed(names: list[str]) -> str:
    if len(names) == 1:
        return names[0]
    return f"{', '.join(names[:-1])} and {names[-1]}"


def _seconds(params: Mapping[str, Any], *keys: str) -> float | None:
    for key in keys:
        value = params.get(key)
        if isinstance(value, (int, float)) and not isinstance(value, bool) and 0 < value < 1e7:
            return value * 60 if key == "minutes" else value
    return None


def _values(key: str, params: Mapping[str, Any], area: Area | None) -> dict[str, str]:
    """Work out every word a sentence may use. Each has something sensible when not known."""
    person = params.get("person") is not False
    where = place(area) if area else ""
    lasted = _seconds(params, "seconds", "count", "minutes")
    name = _text(params, "door", "name", "names", "device")
    if not name:
        name = _NAMELESS.get(key) or (the(area.name) if area else "a device")
    names = params.get("names")
    several = isinstance(names, (list, tuple)) and name == _text({"names": names}, "names")
    several = several and sum(isinstance(each, str) for each in names) > 1  # Some have no name.
    by = _text(params, "by", "who")
    mode = params.get("mode")
    return {
        "area": the(area.name) if area else "the car" if key.startswith("car") else "the area",
        "Area": _capital(the(area.name)) if area else "The car",
        "place": where or ("inside" if key in _INSIDE else "outside"),
        "where": f" {where}" if where else "",
        "name": name,
        "Name": _capital(name),
        "Door": _capital(the(area.name) if area else name),  # Shorter than a sensor's name.
        "Someone": "Someone is" if person else "Something is moving",
        "Still": "Someone is still" if person else "There’s still movement",
        "They": "They’ve" if person else "It’s",
        "they": "they’ve" if person else "it’s",
        "time": how_long(lasted) if lasted else "a while",
        "soon": f"within {how_long(lasted)}" if lasted else "now",
        "inside": f"inside, {where}" if where else "inside",
        "is": "are" if several else "is",
        "isnt": "aren’t" if several else "isn’t",
        "has": "have" if several else "has",
        "them": "them" if several else "it",
        "batteries": "batteries" if several else "battery",
        "was": "were" if several else "was",
        "it": "they" if several else "it",
        "It": "They" if several else "It",
        "by": f" by {by}" if by else "",
        "By": _capital(by) if by else "Someone",
        "who": f", {by}" if by else "",
        "mode": MODES.get(mode, "another setting"),
        "sirens": " Lookout has turned on the sirens." if params.get("sirens") is True else "",
    }


def _own(sentence: str, area: Area | None) -> str:
    """Fill in a sentence the user wrote. Only {area} means anything; the rest stays as it is."""
    name = area.name if area else "house"
    # So "the {area}" suits both "Driveway" and "Sam's car".
    text = re.sub(r"\bthe\s+\{area\}", lambda _: the(name), sentence, flags=re.IGNORECASE)
    return " ".join(text.replace("{area}", name).split())[:_LONGEST]


def message(
    key: str,
    params: Mapping[str, Any] | None = None,
    area: Area | None = None,
    own: Mapping[str, Any] | None = None,
) -> Words:
    """Give the words for an alert. own is the user's wording, which changes the speech."""
    params = params or {}
    values = _values(key, params, area)
    title, body, speech = _MESSAGES.get(
        _variant(key, params, area),
        ("Lookout noticed something{where}", "Open Lookout to see what it was.", ""),
    )
    text = body.format_map(values)
    if look := _text(params, "look"):
        text = f"{text} The camera shows: {look}"
    spoken = speech.format_map(values)
    if own and key in OWN_KEYS and isinstance(mine := own.get(key), str) and mine.strip():
        spoken = _own(mine, area)
    # Voices read a curly apostrophe badly, and some spell it out.
    return Words(_capital(title.format_map(values)), text, _capital(spoken.replace("’", "'")))


def history(key: str, params: Mapping[str, Any] | None = None, area: Area | None = None) -> str:
    """Give one line of history."""
    params = params or {}
    line = _HISTORY.get(_variant(key, params, area), "Something was noticed{where}")
    return _capital(line.format_map(_values(key, params, area)))


def button(press: Press) -> str:
    """Give a button's name."""
    return BUTTONS[press]


def headline(
    level: Level,
    mode: Mode,
    area: Area | None = None,
    params: Mapping[str, Any] | None = None,
) -> tuple[str, str]:
    """Give the top of the page: a headline and one more sentence.

    params: person, name, seconds and sirens as above. key is the incident's latest record,
    which says what is urgent. alerts is how many went out since the mode was turned on.
    Leave out what isn't known.
    """
    params = params or {}
    key = "entry" if level is Level.ENTRY else str(params.get("key") or "")
    values = _values(key, params, area)
    match level:
        case Level.SEEN:
            words = ("{Someone} {place}", "No alert has been sent.")
        case Level.LINGERING:
            words = ("{Someone} {place}", "{They} stayed long enough for the first alert.")
        case Level.URGENT:
            words = _urgent(params, area)
        case Level.ENTRY:
            inside = area and area.kind is Kind.INSIDE
            words = ("Put in your code", "Movement {place}." if inside else "{Name} opened.")
        case Level.WARNING:
            words = ("Movement inside", "If it’s you, put in your code now.")
        case Level.BREAK_IN:
            words = ("Possible break-in", "There are signs of someone {inside}.{sirens}")
        case Level.CHECKING:
            words = ("Is everything OK?", "The alarm has stopped. Lookout is still watching.")
        case _:
            words = _quiet(mode, params.get("alerts"))
    return tuple(_capital(each.format_map(values)) for each in words)


# What is urgent, by the latest record of the incident, and what to do about it.
_URGENT: dict[str, tuple[str, str]] = {
    "still_there": ("Still {place}", "{They} been there for {time}. Look at the camera now."),
    "one_sign": ("Movement {place}", "It may be nothing. Look at the camera now."),
    "moving_inside": ("Movement {place}", "Look at the camera now."),
    "more_inside": ("More movement {place}", "If it isn’t one of you, stay where you are."),
    "door_no_code": ("{Door} opened, and no code", "Look at the cameras now."),
    "door_no_code_inside": ("Movement {place}, and no code", "Look at the cameras now."),
    "car_opened": ("{Area} was opened", "If it wasn’t you, look at the camera now."),
    "restarted_during": ("Restarted during an alert", "Check the cameras now."),
}


def _urgent(params: Mapping[str, Any], area: Area | None) -> tuple[str, str]:
    key = _variant(str(params.get("key") or ""), params, area)
    return _URGENT.get(key, ("Something was noticed{where}", "Look at the camera now."))


def _quiet(mode: Mode, alerts: Any) -> tuple[str, str]:
    if mode is Mode.OFF:
        return "Lookout is off", "It keeps a history, but it won’t tell anyone or sound a siren."
    when = "tonight" if mode is Mode.NIGHT else "while you’ve been away"
    if not isinstance(alerts, int):
        return "All quiet", "Lookout is watching."
    if not alerts:
        return "All quiet", f"Nobody has stayed outside {when}."
    were = "has been 1 alert" if alerts == 1 else f"have been {alerts} alerts"
    return "All quiet now", f"There {were} {when}."


# What is said unless the user changes it, for the setup page. A real one is a little fuller:
# it has the time, and "on the driveway" rather than "by the driveway".
SPOKEN = {
    key: message(
        key, area=Area("", "{area}", Kind.CAR if key == "car_opened" else Kind.FRONT)
    ).speech
    for key in OWN_KEYS
}
