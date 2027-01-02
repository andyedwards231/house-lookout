"""The one-time copy from Wall Panel, with an invented house that uses everything."""

import json
from copy import deepcopy

import pytest

from custom_components.house_lookout.const import SECTIONS, SLOTS
from custom_components.house_lookout.house import async_import_wall_panel
from custom_components.house_lookout.layout import blank_layout, check_layout

from .conftest import KEY

OLD = "wall_panel.layout"


def full_layout(house):
    """The biggest layout there can be: every slot, reading, style and list in use."""

    def ref(entity_id, area=None):
        return {"id": house.add(entity_id, "1", area).id, "entity_id": entity_id}

    def loose(entity_id):
        house.hass.states.async_set(entity_id, "1")
        return {"id": None, "entity_id": entity_id}

    styles = [
        ("light", "slider", True),
        ("light", "toggle", True),
        ("fan", "slider", False),
        ("fan", "toggle", False),
        ("switch", "toggle", True),
        ("switch", "toggle", False),
        ("input_boolean", "toggle", True),
        ("climate", "target", False),
        ("climate", "toggle", False),
        ("number", "target", False),
        ("input_number", "target", False),
    ]
    rooms = []
    for number in range(30):
        area = house.areas.async_create(f"Area {number}").id if number % 3 else None
        rooms.append(
            {
                "id": f"room-{number}",
                "name": f"Room {number}",
                "area_id": area,
                "temperature": ref(f"sensor.temperature_{number}"),
                "humidity": ref(f"climate.humidity_{number}") if number % 2 else None,
                "light_level": loose(f"sensor.light_level_{number}"),
                "controls": [
                    {
                        "id": f"control_{index}",
                        "name": None if index % 4 == 0 else f"Control {index}",
                        "ref": ref(f"{domain}.r{number}_c{index}", area),
                        "style": style,
                        "light": light,
                        "details": [
                            {
                                "ref": ref(f"sensor.r{number}_c{index}_d{each}"),
                                "label": "Battery" if each else "",
                            }
                            for each in range(index % 5)
                        ],
                    }
                    for index, (domain, style, light) in enumerate(styles)
                ],
                "known": [ref(f"light.known_{number}_{each}", area) for each in range(5)],
            }
        )
    return {
        "theme": "dark",
        "household": "clock",
        "sections": [
            {"key": key, "visible": index % 2 == 0} for index, key in enumerate(reversed(SECTIONS))
        ],
        "limits": {"high": 900, "very_high": 2500},
        "water_price": 3.85,
        "rate_limits": {"low": 10.5, "high": 25},
        "devices": [
            {"id": f"device-{each}", "name": f"Device {each}", "power": ref(f"sensor.power_{each}")}
            for each in range(20)
        ],
        "slots": {key: ref(f"{domains[-1]}.slot_{key}") for key, domains in SLOTS.items()},
        "places": [
            {"id": f"place-{each}", "ref": loose(f"zone.place_{each}"), "name": f"Place {each}"}
            for each in range(30)
        ],
        "people": [
            {
                "id": f"person-{each}",
                "name": f"Person {each}" if each % 2 else None,
                "ref": ref(f"person.number_{each}"),
                "tracker": ref(f"device_tracker.phone_{each}") if each % 3 else None,
            }
            for each in range(10)
        ],
        "cars": [
            {
                "id": f"car-{each}",
                "name": f"Car {each}",
                "battery": ref(f"sensor.car_{each}_battery"),
                "range": ref(f"sensor.car_{each}_range") if each else None,
            }
            for each in range(6)
        ],
        "rooms": rooms,
        "removed": [
            *(ref(f"light.removed_{each}") for each in range(20)),
            # Long gone from Home Assistant, but still remembered.
            *({"id": f"gone{each}", "entity_id": f"fan.gone_{each}"} for each in range(20)),
        ],
    }


@pytest.fixture
def old_file(hass, tmp_path):
    """Where the older integration keeps its layout."""
    hass.config.config_dir = str(tmp_path)
    path = tmp_path / ".storage" / OLD
    path.parent.mkdir()
    return path


def write(path, layout, **envelope):
    data = {"revision": 7, "layout": layout}
    whole = {"version": 1, "minor_version": 1, "key": OLD, "data": data, **envelope}
    path.write_text(json.dumps(whole))


async def test_everything_is_copied_exactly(hass, house, old_file, hass_storage):
    layout = full_layout(house)
    assert check_layout(deepcopy(layout)) == layout  # Nothing here is filled in for us.
    write(old_file, layout)
    before = old_file.read_bytes()
    panel = await house.start(chosen=False)
    assert panel.layout == layout
    assert hass_storage[KEY]["data"] == {"revision": 1, "layout": layout}
    assert panel.view(True)["problems"] == 0
    view = panel.view(True)["layout"]
    assert len(view["rooms"]) == 30 and all(view["slots"].values())
    # The older integration's file is left exactly as it was, with nothing beside it.
    assert await hass.config_entries.async_remove(house.entry.entry_id)
    assert old_file.read_bytes() == before
    assert list(old_file.parent.iterdir()) == [old_file]


async def test_it_is_copied_only_once(hass, house, old_file):
    layout = house.chosen()
    write(old_file, layout)
    panel = await house.start(chosen=False)
    mine = deepcopy(panel.edit()["layout"])
    mine["rooms"] = mine["rooms"][:1]
    await panel.async_save(panel.revision, mine)
    layout["theme"] = "light"
    write(old_file, layout)
    await hass.config_entries.async_reload(house.entry.entry_id)
    assert len(house.panel.layout["rooms"]) == 1
    assert house.panel.layout["theme"] == "home_assistant"


async def test_a_blank_start_is_not_replaced_later(hass, house, old_file):
    await house.start(chosen=False)
    write(old_file, house.chosen())
    await hass.config_entries.async_reload(house.entry.entry_id)
    assert house.panel.layout == blank_layout()


async def test_a_damaged_layout_of_our_own_is_not_replaced_by_the_old_one(
    house, old_file, hass_storage
):
    write(old_file, house.chosen())
    hass_storage[KEY] = {"version": 1, "minor_version": 1, "key": KEY, "data": {"layout": 5}}
    assert (await house.start()).layout == blank_layout()


async def test_renamed_since_it_was_saved(hass, house, old_file):
    write(old_file, house.chosen())
    house.entities.async_update_entity("light.corner_lamp", new_entity_id="light.renamed_lamp")
    hass.states.async_set("light.renamed_lamp", "on")
    await house.start(chosen=False)
    assert "light.renamed_lamp" in house.shown()
    assert "light.corner_lamp" not in str(house.panel.layout)


async def test_no_old_integration(hass, house, old_file, caplog):
    caplog.set_level("INFO")
    assert await async_import_wall_panel(hass) is None
    assert "no Wall Panel layout" in caplog.text
    assert (await house.start(chosen=False)).layout == blank_layout()


@pytest.mark.parametrize(
    "content",
    [
        "",
        "{not json",
        "[]",
        "5",
        "null",
        "{}",
        '{"version": 1}',
        '{"version": "1", "data": {}}',
        '{"version": 1, "data": []}',
        '{"version": 1, "data": {"layout": null}}',
        '{"version": 1, "data": {"layout": {"rooms": 5}}}',
        '{"version": 2, "data": {"layout": {}}}',
    ],
)
async def test_a_damaged_file_is_left_alone(house, old_file, content, caplog):
    caplog.set_level("INFO")
    old_file.write_text(content)
    assert (await house.start(chosen=False)).layout == blank_layout()
    assert "Wall Panel layout" in caplog.text
    assert old_file.read_text() == content
    assert list(old_file.parent.iterdir()) == [old_file]


async def test_an_older_file_is_upgraded(hass, house, old_file):
    layout = house.chosen()
    for key in ("theme", "sections", "removed"):
        del layout[key]
    layout["slots"] = {"retired": {"id": None, "entity_id": "sensor.x"}}
    write(old_file, None, minor_version=0, data=layout)
    copied = await async_import_wall_panel(hass)
    assert [room["name"] for room in copied["rooms"]] == ["Living Room", "Kitchen"]
    assert copied["slots"] == dict.fromkeys(SLOTS) and copied["removed"] == []
