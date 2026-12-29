"""What pages are sent: part 4 of docs/ARCHITECTURE.md."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from . import wording
from .act import as_area
from .engine.types import Kind, Level, Mode
from .settings import answering, device_key, ref_key
from .watch import read_sensor

if TYPE_CHECKING:
    from .lookout import Lookout


def everyone(lookout: Lookout, now: float) -> dict[str, Any]:
    """Give what every account is sent. The rest is in Lookout.page()."""
    view = lookout.engine.view(now)
    settings = lookout.settings
    chosen = {area["id"]: area for area in settings["areas"]}
    areas = [
        _area(lookout, area, chosen[area["id"]]) for area in view["areas"] if area["id"] in chosen
    ]
    gaps = _gaps(lookout, view)
    headline, detail = _headline(lookout, view, chosen, now)
    return {
        **view,
        "now": now,
        "ready": True,
        "finished": settings["finished"],
        "headline": headline,
        "detail": detail,
        "code_set": lookout.code.is_set,
        "incident": _incident(lookout, view["incident"], chosen),
        "areas": areas,
        "problems": lookout.problems(),
        "protected": "off" if view["mode"] == Mode.OFF else "partly" if gaps else "full",
        "devices": lookout.watch.devices,
        "tested_at": lookout.memo.get("tested_at"),
    }


def _headline(
    lookout: Lookout, view: dict[str, Any], chosen: dict[str, dict[str, Any]], now: float
) -> tuple[str, str]:
    if lookout.store.damaged:
        return "Lookout isn’t guarding anything", lookout.store.damaged
    incident = view["incident"] or {}
    area = as_area(chosen.get(incident.get("area"), {}))
    sirens = view["sirens"]
    if sirens and sirens["area"] and view["level"] == Level.QUIET:
        where = as_area(chosen.get(sirens["area"], {}))
        return wording.message("hand_siren", {}, where).title, ""
    if view["level"] == Level.QUIET and (gaps := _gaps(lookout, view)):
        return _uncovered(lookout, view["mode"], gaps, chosen)
    params: dict[str, Any] = {
        "sirens": bool(sirens) and sirens["area"] is None,
        "alerts": lookout.memo.get("alerts", 0),
    }
    if area:
        seen = lookout.watch.sees(area.id)
        params["person"] = seen or lookout.persons.get(area.id, True)
        params["name"] = lookout.door_name(area.id, incident.get("device"))
        params["seconds"] = round(now - incident["started"])
        keys = [each["key"] for each in incident["times"] if each["area"] == area.id]
        params["key"] = keys[-1] if keys else None
    return wording.headline(Level(view["level"]), Mode(view["mode"]), area, params)


def _incident(
    lookout: Lookout, incident: dict[str, Any] | None, chosen: dict[str, dict[str, Any]]
) -> dict[str, Any] | None:
    if incident is None:
        return None
    times = []
    for each in incident["times"]:
        text = lookout.lines.get((incident["id"], each["key"], each["area"]))
        # Lines from before a restart have lost their names.
        area = as_area(chosen.get(each["area"], {}))
        times.append(
            {
                "at": each["at"],
                "key": each["key"],
                "text": text or wording.history(each["key"], {}, area),
            }
        )
    device = lookout.watch.name(incident["device"]) if incident["device"] else None
    return {**incident, "device": device or None, "times": times}


def _gaps(lookout: Lookout, view: dict[str, Any]) -> list[str | None]:
    """Give what should be watched now and isn't, all of it or in part. None is a siren."""
    if view["mode"] == Mode.OFF:
        return []
    watched = {area["id"] for area in view["areas"] if area["watched"]}
    failed = {failure["area"] for failure in lookout.failed.values()}
    failed |= {area["id"] for area in view["areas"] if area["state"] == "fault"}
    failed |= {area["id"] for area in lookout.settings["areas"] if blind(area)}
    # What has no area, such as an indoor siren, matters everywhere.
    return sorted(failed & (watched | {None}), key=str)


def _uncovered(
    lookout: Lookout, mode: str, gaps: list[str | None], chosen: dict[str, dict[str, Any]]
) -> tuple[str, str]:
    """Say what isn't watched, when nothing else is going on."""
    on = wording.MODES[Mode(mode)]
    names = [each["name"] for each in lookout.failed.values() if each["area"] in gaps]
    stopped = f"{names[0]} stopped answering." if len(names) == 1 else "Some devices stopped."
    rest = "Everything else is being watched."
    areas = [chosen[gap] for gap in gaps if gap in chosen]
    if not areas:
        return f"{on}, but a siren or sensor isn’t answering", f"{stopped} {rest}"
    if len(areas) > 1:
        listed = ", ".join(area["name"] for area in areas)
        return f"{on}, but some areas aren’t covered", f"Not fully covered: {listed}. {rest}"
    refs = [ref for use in ("people", "movement", "opens") for ref in areas[0][use]]
    works = any(
        not {device_key(lookout.hass, ref), ref_key(ref)} & lookout.failed.keys() for ref in refs
    )
    if blind(areas[0]):
        stopped = "Nothing has been chosen to watch it."
    elif not names:
        stopped = "Something there stopped answering."
    fully = "fully " if works else ""
    return f"{on}, but {wording.the(areas[0]['name'])} isn’t {fully}covered", f"{stopped} {rest}"


def blind(area: dict[str, Any]) -> bool:
    """Whether nothing was chosen that could notice anything in an area."""
    sees = area["people"] or area["movement"]
    match area["kind"]:
        case Kind.WAY_IN:
            return not area["opens"]
        case Kind.CAR:
            return not (sees or area["opens"])
    return not sees


def _area(lookout: Lookout, area: dict[str, Any], chosen: dict[str, Any]) -> dict[str, Any]:
    state, text = _state(lookout, area, chosen)
    return {
        **area,
        "state": state,
        "text": text,
        "cameras": lookout.cameras(area["id"]),
        "box": None,
    }


def _state(lookout: Lookout, area: dict[str, Any], chosen: dict[str, Any]) -> tuple[str, str]:
    state = area["state"]
    if state == "away":
        return state, "Out"
    if state == "fault":
        return state, "Not answering"
    if state in ("seen", "moving"):
        person = lookout.watch.sees(area["id"])
        return state, "Someone there" if person else "Movement"
    if chosen["opens"] and area["kind"] in (Kind.WAY_IN, Kind.CAR):
        # Read now: the rules don't count a door that was open before they began.
        return _door(lookout, chosen)
    return "quiet", "Nobody there"


def _door(lookout: Lookout, chosen: dict[str, Any]) -> tuple[str, str]:
    locks, others = [], []
    for ref in chosen["opens"]:
        entity_id = lookout.resolve(ref)
        state = lookout.hass.states.get(entity_id) if entity_id else None
        if answering(state):
            (locks if state.domain == "lock" else others).append(read_sensor(state))
    if True in others:
        return "open", "Open"
    if locks:
        return ("unlocked", "Unlocked") if locks != [False] * len(locks) else ("locked", "Locked")
    return ("quiet", "Closed") if others else ("quiet", "Not answering")
