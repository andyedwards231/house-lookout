"""What the house pages show: the rules, the links to entities and the live form.

A link to an entity is {"id": registry ID or None, "entity_id": last known name}.
The registry ID survives a rename. The name is the fallback for entities that are
not in the registry.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import probatio as vol
from homeassistant.core import HomeAssistant, callback, split_entity_id, valid_entity_id
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import entity_registry as er

from .const import (
    AUTO_DOMAINS,
    CONTROL_STYLES,
    HOUSEHOLD,
    LIMITS,
    SECTIONS,
    SLOTS,
    SUGGESTED_DOMAINS,
    THEMES,
)

type Ref = dict[str, str | None]
type Layout = dict[str, Any]

ROOM_READINGS = {
    "temperature": ("sensor", "climate"),
    "humidity": ("sensor", "climate"),
    "light_level": ("sensor",),
}


class LayoutError(HomeAssistantError):
    """The layout can't be used, with a reason a person can read."""


# ---------- Rules ----------


def _entity_id(value: Any) -> str:
    if not isinstance(value, str) or len(value) > 255 or not valid_entity_id(value):
        raise vol.Invalid("not an entity")
    return value


def _ref(domains: tuple[str, ...]):
    shape = vol.Schema(
        {
            vol.Optional("id", default=None): vol.Any(None, vol.All(str, vol.Length(1, 64))),
            vol.Required("entity_id"): _entity_id,
        }
    )

    def check(value: Any) -> Ref:
        ref = shape(value)
        if split_entity_id(ref["entity_id"])[0] not in domains:
            raise vol.Invalid(f"{ref['entity_id']} can't be used here")
        return ref

    return check


def _text(limit: int):
    def check(value: Any) -> str:
        if not isinstance(value, str):
            raise vol.Invalid("not text")
        value = " ".join(value.split())
        if len(value) > limit:
            raise vol.Invalid(f"longer than {limit} characters")
        return value

    return check


def _name(value: Any) -> str:
    if not (value := _text(60)(value)):
        raise vol.Invalid("a name is missing")
    return value


def _bool(value: Any) -> bool:
    if not isinstance(value, bool):
        raise vol.Invalid("not true or false")
    return value


def _limits(value: Any) -> dict[str, int]:
    """Two whole numbers of watts, the second above the first."""
    if not isinstance(value, dict) or set(value) != set(LIMITS):
        raise vol.Invalid("the limits aren't complete")
    if any(type(each) is not int or not 1 <= each <= 100_000 for each in value.values()):
        raise vol.Invalid("a limit isn't a whole number of watts")
    if value["very_high"] <= value["high"]:
        raise vol.Invalid("red has to start above yellow")
    return dict(value)


_NO_RATES = {"low": None, "high": None}


def _rate_limits(value: Any) -> dict[str, float | None]:
    """Where the electricity rate turns green and red, in the units it's shown in."""
    if not isinstance(value, dict) or set(value) != {"low", "high"}:
        raise vol.Invalid("the rate limits aren't complete")
    for each in value.values():
        if each is not None and (type(each) not in (int, float) or not abs(each) <= 100_000):
            raise vol.Invalid("a rate limit isn't a sensible number")
    if None not in value.values() and value["high"] < value["low"]:
        raise vol.Invalid("the rate would be low and high at once")
    return dict(value)


def _price(value: Any) -> float | None:
    """The price of a cubic metre of water, or nothing."""
    if value is None:
        return None
    if type(value) not in (int, float) or not 0 < value <= 1000:
        raise vol.Invalid("the water price isn't a sensible number")
    return value


def _unique(key: str):
    def check(items: list[dict]) -> list[dict]:
        if len({item[key] for item in items}) != len(items):
            raise vol.Invalid(f"the same {key} is used twice")
        return items

    return check


def _many(item: Any, most: int, *checks: Any):
    return vol.All([item], vol.Length(max=most), *checks)


def _control(value: Any) -> dict:
    control = _CONTROL(value)
    domain = split_entity_id(control["ref"]["entity_id"])[0]
    styles = CONTROL_STYLES[domain]
    if control["style"] not in styles:
        raise vol.Invalid(f"{control['ref']['entity_id']} can't be shown that way")
    if domain == "light":
        control["light"] = True
    elif domain not in ("switch", "input_boolean"):
        control["light"] = False
    return control


_KEY = vol.All(str, vol.Match(r"^[a-z0-9_-]{1,40}\Z"))
_OPTIONAL_NAME = vol.Any(None, _name)
_ANY_REF = vol.Schema(
    {vol.Optional("id", default=None): vol.Any(None, str), vol.Required("entity_id"): _entity_id}
)
_CONTROL = vol.Schema(
    {
        vol.Required("id"): _KEY,
        vol.Required("name"): _OPTIONAL_NAME,
        vol.Required("ref"): _ref(tuple(CONTROL_STYLES)),
        vol.Required("style"): str,
        vol.Optional("light", default=False): _bool,
        vol.Optional("details", default=list): _many(
            {
                vol.Required("ref"): _ref(("sensor", "binary_sensor")),
                vol.Optional("label", default=""): _text(30),
            },
            4,
        ),
    }
)
_ROOM = vol.Schema(
    {
        vol.Required("id"): _KEY,
        vol.Required("name"): _name,
        vol.Required("area_id"): vol.Any(None, vol.All(str, vol.Length(1, 255))),
        **{
            vol.Optional(key, default=None): vol.Any(None, _ref(domains))
            for key, domains in ROOM_READINGS.items()
        },
        vol.Optional("controls", default=list): _many(_control, 40, _unique("id")),
        # Lights and fans that were already in the area when the room was linked.
        vol.Optional("known", default=list): _many(_ANY_REF, 500),
    }
)
SCHEMA = vol.Schema(
    {
        vol.Required("theme"): vol.In(THEMES),
        vol.Required("sections"): vol.All(
            [{vol.Required("key"): vol.In(SECTIONS), vol.Required("visible"): _bool}],
            vol.Length(len(SECTIONS), len(SECTIONS)),
            _unique("key"),
        ),
        vol.Required("slots"): {
            vol.Optional(key, default=None): vol.Any(None, _ref(domains))
            for key, domains in SLOTS.items()
        },
        vol.Optional("household", default=HOUSEHOLD[0]): vol.In(HOUSEHOLD),
        vol.Optional("limits", default=lambda: dict(LIMITS)): _limits,
        vol.Required("places"): _many(
            {
                vol.Required("id"): _KEY,
                vol.Required("ref"): _ref(("zone",)),
                vol.Required("name"): _name,
            },
            30,
            _unique("id"),
        ),
        vol.Required("people"): _many(
            {
                vol.Required("id"): _KEY,
                vol.Required("name"): _OPTIONAL_NAME,
                vol.Required("ref"): _ref(("person", "device_tracker")),
                vol.Optional("tracker", default=None): vol.Any(None, _ref(("device_tracker",))),
            },
            10,
            _unique("id"),
        ),
        vol.Required("cars"): _many(
            {
                vol.Required("id"): _KEY,
                vol.Required("name"): _name,
                vol.Optional("battery", default=None): vol.Any(None, _ref(("sensor",))),
                vol.Optional("range", default=None): vol.Any(None, _ref(("sensor",))),
            },
            6,
            _unique("id"),
        ),
        # What can be seen using electricity, each by its power sensor.
        vol.Optional("devices", default=list): _many(
            {
                vol.Required("id"): _KEY,
                vol.Required("name"): _name,
                vol.Required("power"): _ref(("sensor",)),
            },
            20,
            _unique("id"),
        ),
        vol.Optional("water_price", default=None): _price,
        vol.Optional("rate_limits", default=lambda: dict(_NO_RATES)): _rate_limits,
        vol.Required("rooms"): _many(_ROOM, 30, _unique("id")),
        # Things a person took off the panel. They never come back by themselves.
        vol.Optional("removed", default=list): _many(_ANY_REF, 1000),
    }
)


def check_layout(value: Any) -> Layout:
    """Return a clean copy of a layout, or say what is wrong with it."""
    try:
        return SCHEMA(value)
    except vol.Invalid as err:
        raise LayoutError(f"The layout isn’t valid: {err}") from err


def blank_layout() -> Layout:
    """A layout with nothing chosen yet."""
    return check_layout(upgrade_layout({}))


def upgrade_layout(value: Any) -> Any:
    """Fill in anything an older version did not have, and drop what has gone."""
    if not isinstance(value, dict):
        return value
    layout: Layout = {"theme": THEMES[0], "household": HOUSEHOLD[0]}
    layout |= {"slots": {}, "limits": dict(LIMITS)}
    layout |= {"places": [], "people": [], "cars": [], "rooms": []}
    layout |= {"devices": [], "water_price": None, "rate_limits": dict(_NO_RATES)}
    layout |= {key: item for key, item in value.items() if key in (*layout, "sections", "removed")}
    seen = [
        section
        for section in layout.get("sections") or []
        if isinstance(section, dict) and section.get("key") in SECTIONS
    ]
    names = {section["key"] for section in seen}
    layout["sections"] = seen + [
        {"key": key, "visible": True} for key in SECTIONS if key not in names
    ]
    if layout["household"] == "groups":  # Up to 1.0.4. The tiles took its place.
        layout["household"] = HOUSEHOLD[0]
    if isinstance(layout["slots"], dict):
        layout["slots"] = {key: ref for key, ref in layout["slots"].items() if key in SLOTS}
    return layout


# ---------- Links to entities ----------


def find_entry(registry: er.EntityRegistry, ref: Ref) -> er.RegistryEntry | None:
    """Follow a link to its registry entry, by ID and then by name."""
    if ref.get("id") and (entry := registry.entities.get_entry(ref["id"])):
        return entry
    # Never in the registry before, or deleted and added again with the same name.
    return registry.entities.get(ref["entity_id"])


def resolve_ref(hass: HomeAssistant, ref: Ref | None) -> tuple[str | None, str | None]:
    """Return (entity now, why it can't be shown)."""
    if ref is None:
        return None, None
    if entry := find_entry(er.async_get(hass), ref):
        return (None, "disabled") if entry.disabled else (entry.entity_id, None)
    if hass.states.get(ref["entity_id"]) is not None:
        return ref["entity_id"], None
    if ref.get("id") is None and not hass.is_running:
        return ref["entity_id"], None  # It may still be starting up.
    return None, "removed"


def every_ref(layout: Layout) -> Iterator[Ref]:
    """Walk through every link in a layout, including the ones not on show."""
    yield from shown_refs(layout)
    for room in layout["rooms"]:
        yield from room["known"]
    yield from layout["removed"]


def shown_refs(layout: Layout) -> Iterator[Ref]:
    """Walk through the links the wall needs."""
    for _, ref, _ in _places(layout):
        yield ref


def _places(layout: Layout) -> Iterator[tuple[dict, Ref, dict]]:
    """Every link on show, with where it is and how to describe it."""
    for key, ref in layout["slots"].items():
        if ref:
            yield {"kind": "slot", "key": key}, ref, {}
    for person in layout["people"]:
        where = {"kind": "person", "id": person["id"]}
        yield {**where, "key": "ref"}, person["ref"], {"name": person["name"]}
        if person["tracker"]:
            yield {**where, "key": "tracker"}, person["tracker"], {"of": person["name"]}
    for place in layout["places"]:
        where = {"kind": "place", "id": place["id"], "key": "ref"}
        yield where, place["ref"], {"name": place["name"]}
    for car in layout["cars"]:
        for key in ("battery", "range"):
            if car[key]:
                yield {"kind": "car", "id": car["id"], "key": key}, car[key], {"of": car["name"]}
    for device in layout["devices"]:
        where = {"kind": "device", "id": device["id"], "key": "power"}
        yield where, device["power"], {"of": device["name"]}
    for room in layout["rooms"]:
        for key in ROOM_READINGS:
            if room[key]:
                where = {"kind": "room", "id": room["id"], "key": key}
                yield where, room[key], {"room": room["name"]}
        for control in room["controls"]:
            where = {"kind": "control", "room": room["id"], "id": control["id"]}
            about = {"name": control["name"], "room": room["name"]}
            yield {**where, "key": "ref"}, control["ref"], about
            for index, detail in enumerate(control["details"]):
                about = {"of": control["name"], "room": room["name"]}
                yield {**where, "key": "detail", "index": index}, detail["ref"], about


def rebind(hass: HomeAssistant, layout: Layout) -> bool:
    """Keep every link's ID and name current. Return whether anything changed."""
    registry = er.async_get(hass)
    changed = False
    for ref in every_ref(layout):
        entry = find_entry(registry, ref)
        if entry and (ref.get("id"), ref["entity_id"]) != (entry.id, entry.entity_id):
            ref["id"], ref["entity_id"] = entry.id, entry.entity_id
            changed = True
    return changed


def make_ref(hass: HomeAssistant, entity_id: str) -> Ref:
    """Link to an entity by name."""
    entry = er.async_get(hass).entities.get(entity_id)
    return {"id": entry.id if entry else None, "entity_id": entity_id}


# ---------- Areas ----------


@callback
def area_candidates(hass: HomeAssistant) -> dict[str, list[er.RegistryEntry]]:
    """List each area's ordinary lights, fans and switches.

    Settings, diagnostics and hidden or disabled entities are left out. Locks,
    sirens, alarms and covers are not of these kinds, so they never appear.
    """
    areas: dict[str, list[er.RegistryEntry]] = {}
    for entry in er.async_get(hass).entities.values():
        if (
            entry.domain not in SUGGESTED_DOMAINS
            or entry.entity_category is not None
            or entry.hidden_by is not None
            or entry.disabled
        ):
            continue
        if area_id := er.async_get_effective_area_id(hass, entry):
            areas.setdefault(area_id, []).append(entry)
    for entries in areas.values():
        entries.sort(key=lambda entry: entry.entity_id)
    return areas


def _matches(registry: er.EntityRegistry, refs: list[Ref]) -> set[str]:
    return {entry.id for ref in refs if (entry := find_entry(registry, ref))}


@callback
def automatic_controls(hass: HomeAssistant, layout: Layout) -> dict[str, list[dict]]:
    """Lights and fans that joined a linked area after the room was set up."""
    registry = er.async_get(hass)
    candidates = area_candidates(hass)
    taken = _matches(registry, layout["removed"]) | _matches(
        registry, [control["ref"] for room in layout["rooms"] for control in room["controls"]]
    )
    result: dict[str, list[dict]] = {}
    for room in layout["rooms"]:
        known = _matches(registry, room["known"])
        for entry in candidates.get(room["area_id"], ()):
            if entry.domain not in AUTO_DOMAINS or entry.id in known or entry.id in taken:
                continue
            taken.add(entry.id)
            result.setdefault(room["id"], []).append(
                {
                    "id": f"auto-{entry.id}",
                    "name": None,
                    "ref": {"id": entry.id, "entity_id": entry.entity_id},
                    "style": CONTROL_STYLES[entry.domain][0],
                    "light": entry.domain == "light",
                    "details": [],
                }
            )
    return result


def known_refs(hass: HomeAssistant, area_id: str | None) -> list[Ref]:
    """Note the lights and fans an area has now, so only later ones are new."""
    return [
        {"id": entry.id, "entity_id": entry.entity_id}
        for entry in area_candidates(hass).get(area_id, ())
        if entry.domain in AUTO_DOMAINS
    ]


# ---------- What the page receives ----------


@callback
def resolve_layout(hass: HomeAssistant, layout: Layout) -> dict[str, Any]:
    """Turn a saved layout into the entities to show right now."""

    def now(ref: Ref | None) -> str | None:
        return resolve_ref(hass, ref)[0]

    def controls(room: dict) -> list[dict]:
        return [
            {
                "id": control["id"],
                "name": control["name"],
                "entity": entity_id,
                "style": control["style"],
                "light": control["light"],
                "details": [
                    {"entity": found, "label": detail["label"]}
                    for detail in control["details"]
                    if (found := now(detail["ref"]))
                ],
            }
            for control in (*room["controls"], *automatic.get(room["id"], ()))
            if (entity_id := now(control["ref"]))
        ]

    automatic = automatic_controls(hass, layout)
    return {
        "theme": layout["theme"],
        "sections": layout["sections"],
        "slots": {key: now(ref) for key, ref in layout["slots"].items()},
        "household": layout["household"],
        "limits": layout["limits"],
        "places": [
            {"zone": zone, "name": place["name"]}
            for place in layout["places"]
            if (zone := now(place["ref"]))
        ],
        "people": [
            {
                "id": person["id"],
                "name": person["name"],
                "entity": now(person["ref"]) or now(person["tracker"]),
                "tracker": now(person["tracker"]),
            }
            for person in layout["people"]
            if now(person["ref"]) or now(person["tracker"])
        ],
        "cars": [
            {
                "id": car["id"],
                "name": car["name"],
                "battery": now(car["battery"]),
                "range": now(car["range"]),
            }
            for car in layout["cars"]
            if now(car["battery"]) or now(car["range"])
        ],
        "devices": [
            {"id": device["id"], "name": device["name"], "power": power}
            for device in layout["devices"]
            if (power := now(device["power"]))
        ],
        "water_price": layout["water_price"],
        "rate_limits": layout["rate_limits"],
        "rooms": [
            {
                "id": room["id"],
                "name": room["name"],
                **{key: now(room[key]) for key in ROOM_READINGS},
                "controls": controls(room),
            }
            for room in layout["rooms"]
        ],
    }


@callback
def layout_problems(hass: HomeAssistant, layout: Layout) -> list[dict[str, Any]]:
    """List links to things that were removed or turned off in Home Assistant."""
    return [
        {**where, "entity_id": ref["entity_id"], "reason": reason, "about": about}
        for where, ref, about in _places(layout)
        if (reason := resolve_ref(hass, ref)[1])
    ]


@callback
def edit_details(hass: HomeAssistant, layout: Layout) -> dict[str, Any]:
    """Everything the Edit page needs, with new lights and fans written in."""
    automatic = automatic_controls(hass, layout)
    draft = {
        **layout,
        "rooms": [
            {**room, "controls": [*room["controls"], *automatic.get(room["id"], [])]}
            for room in layout["rooms"]
        ],
    }
    candidates = area_candidates(hass)
    areas = sorted(ar.async_get(hass).async_list_areas(), key=lambda area: area.name.casefold())
    return {
        "layout": draft,
        "problems": layout_problems(hass, layout),
        "slot_domains": SLOTS,
        "control_styles": CONTROL_STYLES,
        "areas": [
            {
                "area_id": area.id,
                "name": area.name,
                "items": [
                    {"id": entry.id, "entity_id": entry.entity_id}
                    for entry in candidates.get(area.id, ())
                ],
            }
            for area in areas
        ],
    }


@callback
def prepare_save(hass: HomeAssistant, old: Layout, value: Any) -> Layout:
    """Check an edited layout and work out what it means for new entities."""
    layout = check_layout(value)
    registry = er.async_get(hass)
    allowed = {ref["entity_id"] for ref in shown_refs(old)}
    allowed |= {ref["id"] for ref in shown_refs(old) if ref["id"]}
    for ref in shown_refs(layout):
        if (
            find_entry(registry, ref) is None
            and hass.states.get(ref["entity_id"]) is None
            and ref["entity_id"] not in allowed
            and ref["id"] not in allowed
        ):
            raise LayoutError(f"{ref['entity_id']} isn’t in Home Assistant")
    rebind(hass, layout)
    for ref in shown_refs(layout):
        entry = find_entry(registry, ref)
        if entry is None:
            ref["id"] = ref["id"] if ref["id"] in allowed else None
    check_layout(layout)  # A link's ID may have led to another kind of entity.

    areas = ar.async_get(hass)
    before = {room["id"]: room for room in old["rooms"]}
    kept = _matches(
        registry, [control["ref"] for room in layout["rooms"] for control in room["controls"]]
    )
    removed = [*old["removed"], *layout["removed"]]
    for room in layout["rooms"]:
        previous = before.get(room["id"])
        if room["area_id"] and areas.async_get_area(room["area_id"]) is None:
            if previous is None or previous["area_id"] != room["area_id"]:
                raise LayoutError(f"The area for {room['name']} isn’t in Home Assistant")
        if previous and previous["area_id"] == room["area_id"]:
            room["known"] = previous["known"]
        else:
            room["known"] = known_refs(hass, room["area_id"])
    # Whatever was on the panel and no longer is was taken off by hand.
    for room in old["rooms"]:
        for control in room["controls"]:
            entry = find_entry(registry, control["ref"])
            if entry and entry.id not in kept and entry.domain in AUTO_DOMAINS:
                removed.append({"id": entry.id, "entity_id": entry.entity_id})
    fresh, seen = [], set()
    for ref in removed:
        entry = find_entry(registry, ref)
        key = entry.id if entry else ref["id"] or ref["entity_id"]
        if key in seen or key in kept:
            continue
        seen.add(key)
        fresh.append(dict(ref))
    layout["removed"] = fresh[-1000:]
    return layout
