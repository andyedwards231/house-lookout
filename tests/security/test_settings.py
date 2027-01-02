"""The security settings."""
# ruff: noqa: F401, F811 - fixtures are imported by name

import json

import pytest
from homeassistant.core import CoreState
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry, MockUser

from custom_components.house_lookout.engine.types import Kind, Mode
from custom_components.house_lookout.settings import (
    SettingsConflict,
    SettingsError,
    SettingsStore,
    async_forget_settings,
    blank_settings,
    check_settings,
    device_key,
    read_place,
    setup_checks,
    setup_options,
    to_config,
    upgrade_settings,
)
from tests.security.conftest_c import area, home, mock_bluetooth_adapters, real_files, settings

KEY = "house_lookout.security"


def ref(entity_id, id=None):
    return {"id": id, "entity_id": entity_id}


# ----- Shape -----


def test_blank_has_every_key_of_the_contract():
    blank = blank_settings()
    assert blank["areas"] == [] and blank["night"] == {"phones": [], "speakers": []}
    assert blank["night_on"] == {
        "how": "hand",
        "from": "22:30",
        "to": "06:30",
        "follow": None,
        "follow_state": "on",
    }
    assert blank["tablet_return"] == 120
    assert blank["tablet_night"] == {"how": "night", "from": "22:30", "to": "06:30"}
    assert blank["practice"] == {"on": True, "days": 14, "until": None}
    assert blank["finished"] is False
    assert check_settings(blank) == blank
    blank["areas"].append("mine")
    assert blank_settings()["areas"] == []


@pytest.mark.parametrize(
    ("value", "text"),
    [
        (None, "This isn’t something Lookout can use."),
        ({"areas": [area("front", " ")]}, "Name: a name is missing."),
        ({"areas": [area("roof", "Loft")]}, "Loft: must be one of front, private, car"),
        (
            {"areas": [area("front", "Driveway", lights=[ref("lock.gate")])]},
            "Driveway, lights: lock.gate can't be used here.",
        ),
        (
            {"areas": [area("front", "Driveway", times={"first": 60, "second": 30})]},
            "Driveway: the second alert must come after the first.",
        ),
        ({"entry_seconds": 14}, "Time to type the code: must be from 15 to 120."),
        ({"entry_seconds": True}, "Time to type the code: must be a whole number."),
        ({"night_on": {"from": "9pm"}}, "Turning on at night: must be a time such as 22:30."),
        (
            {"tablet_return": 45},
            "Going back to the first page: must be one of 0, 15, 30, 60, 120, 300, 600.",
        ),
        ({"tablet_night": {"to": "7"}}, "Tablets at night: must be a time such as 22:30."),
        (
            {"tablet_night": {"how": "time", "from": "22:00", "to": "22:00"}},
            "Tablets can’t start and stop showing Lookout at the same time.",
        ),
        ({"people": [{"id": "p"}]}, "People, name: something is missing."),
        ({"areas": [area("", "Loft")]}, "Loft: must be one of front, private, car"),
        ({"areas": [area("front", "Loft", when="")]}, "Loft: must be one of both, night, away"),
        ({"preset": "own", "first": 14}, "First alert: must be from 15 to 300."),
        ({"preset": "own", "second": 601}, "Second alert: must be from 30 to 600."),
        ({"siren_minutes": 11}, "Siren time: must be from 1 to 10."),
        ({"history_days": 61}, "Days of history: must be from 1 to 60."),
        ({"colour": "red"}, "This isn’t something Lookout can use."),
        ({"entry_seconds": float("nan")}, "Time to type the code: must be a whole number."),
        ({"entry_seconds": float("inf")}, "Time to type the code: must be a whole number."),
    ],
)
def test_errors_are_readable(value, text):
    with pytest.raises(SettingsError) as err:
        check_settings(value)
    assert text in str(err.value)
    assert "data[" not in str(err.value)


def test_presets_set_the_times_and_own_keeps_them():
    assert settings(preset="strict", first=99)["first"] == 15
    own = settings(preset="own", first=20, second=50)
    assert (own["first"], own["second"]) == (20, 50)


def test_the_same_entity_twice_in_a_list_is_kept_once():
    twice = [ref("binary_sensor.hall"), ref("binary_sensor.hall")]
    assert len(settings(upstairs=twice)["upstairs"]) == 1


def test_upgrade_fills_in_and_drops():
    old = {
        "areas": [area("way_in", "Back door", gone=1)],
        "night": {"phones": ["a"]},
        "practice": {"days": 7},
        "retired": 5,
    }
    new = upgrade_settings(old)
    assert new["areas"][0]["when"] == "both"
    assert new["night"] == {"phones": ["a"], "speakers": []}
    assert new["practice"] == {"on": True, "days": 7, "until": None}
    assert "retired" not in new and "gone" not in new["areas"][0]


def test_to_config(hass):
    sounder = {"id": "s", "ref": ref("siren.hall")}
    chosen = settings(
        areas=[
            area("front", "Driveway", when="night", hand_siren=True, sirens=[sounder]),
            area("private", "Garden", times={"first": 20, "second": 40}, hand_siren=True),
        ],
        siren_minutes=2,
        upstairs=[ref("binary_sensor.landing")],
        practice={"on": True, "days": 2, "until": 500.0},
    )
    config = to_config(hass, chosen, 100)
    drive, garden = config.areas
    assert drive.kind is Kind.FRONT and drive.modes == {Mode.NIGHT}
    assert (drive.first, drive.second, drive.hand_siren) == (30, 120, True)
    assert (garden.first, garden.second, garden.hand_siren) == (20, 40, False)
    assert config.siren_seconds == 120 and config.has_upstairs and not config.sounders
    assert config.practice_until == 500
    assert to_config(hass, chosen, 501).practice_until is None
    chosen["practice"]["until"] = None
    assert to_config(hass, chosen, 100).practice_until == 100 + 2 * 86400
    chosen["practice"]["on"] = False
    assert to_config(hass, chosen, 100).practice_until is None


# ----- The file -----


async def start(hass):
    store = SettingsStore(hass)
    await store.async_start()
    return store


async def test_save_and_load(hass, home):
    store = await start(hass)
    assert store.revision == 0 and store.damaged is None
    value = settings(upstairs=[home.add("binary_sensor.landing")])
    assert await store.async_save(0, value) == 1
    with pytest.raises(SettingsConflict):
        await store.async_save(0, value)
    await store.async_stop()
    again = await start(hass)
    assert again.revision == 1 and again.settings == store.settings


async def test_a_new_link_must_exist_but_an_old_one_may_have_gone(hass, home):
    store = await start(hass)
    value = settings(upstairs=[home.add("binary_sensor.landing")])
    await store.async_save(0, value)
    er.async_get(hass).async_remove("binary_sensor.landing")
    hass.states.async_remove("binary_sensor.landing")
    await store.async_save(1, store.settings)
    value["upstairs"] = [ref("binary_sensor.never")]
    with pytest.raises(SettingsError, match="binary_sensor.never isn’t in Home Assistant"):
        await store.async_save(2, value)
    assert store.revision == 2


async def test_lookout_cannot_watch_itself(hass, home):
    own = er.async_get(hass).async_get_or_create("binary_sensor", "house_lookout", "outside")
    hass.states.async_set(own.entity_id, "off")
    assert own.entity_id not in {each["entity_id"] for each in setup_options(hass, [])["entities"]}
    store = await start(hass)
    link = {"id": own.id, "entity_id": own.entity_id}
    with pytest.raises(SettingsError, match="Lookout’s own"):
        await store.async_save(0, settings(upstairs=[link]))
    assert store.revision == 0


async def test_rename_is_followed_and_saved(hass, home, hass_storage):
    store = await start(hass)
    await store.async_save(0, settings(upstairs=[home.add("binary_sensor.landing")]))
    await home.rename("binary_sensor.landing", "binary_sensor.top_of_stairs")
    assert store.settings["upstairs"][0]["entity_id"] == "binary_sensor.top_of_stairs"
    await store.async_stop()
    saved = hass_storage[KEY]["data"]["settings"]
    assert saved["upstairs"][0]["entity_id"] == "binary_sensor.top_of_stairs"


async def test_a_page_cannot_finish_setup_or_make_up_when_practice_ends(hass, home):
    store = await start(hass)
    value = settings(finished=True, practice={"on": True, "days": 3, "until": 5})
    await store.async_save(0, value)
    assert not store.settings["finished"] and store.settings["practice"]["until"] is None
    await store.async_finish()
    until = home.now + 3 * 86400
    assert store.settings["finished"] and store.settings["practice"]["until"] == until
    await home.wait(60)
    value = settings(**store.settings)  # As it was.
    await store.async_save(2, value)
    assert store.settings["finished"] and store.settings["practice"]["until"] == until
    value["practice"] = {"on": True, "days": 5, "until": None}  # Changed.
    await store.async_save(3, value)
    assert store.settings["practice"]["until"] == home.now + 5 * 86400
    value["practice"]["on"] = False
    await store.async_save(4, value)
    assert store.settings["practice"]["until"] is None


@pytest.mark.parametrize(
    "content",
    [
        "{ not json",
        "",
        "{}",
        json.dumps({"version": 1, "minor_version": 1, "key": KEY, "data": {"revision": 4}}),
        json.dumps({"version": 1, "minor_version": 1, "key": KEY, "data": []}),
        json.dumps({"version": 9, "minor_version": 1, "key": KEY, "data": {}}),
        json.dumps(
            {
                "version": 1,
                "minor_version": 1,
                "key": KEY,
                "data": {"revision": 4, "settings": {"areas": "all"}},
            }
        ),
    ],
)
async def test_damage_is_said_and_kept_until_someone_saves(hass, real_files, content, caplog):
    path = real_files / KEY
    path.write_text(content)
    store = await start(hass)
    assert "isn’t guarding anything" in store.damaged
    assert store.settings == blank_settings()
    assert "can't be used" in caplog.text
    kept = [path for path in real_files.iterdir() if path.name != KEY]
    assert content in [path.read_text() for path in kept]
    await store.async_stop()
    # A restart must not make it look like a new installation.
    store = await start(hass)
    assert store.damaged
    await store.async_save(store.revision, settings(signs=1))
    assert store.damaged is None
    await store.async_stop()
    store = await start(hass)
    assert store.damaged is None and store.settings["signs"] == 1


async def test_a_new_installation_is_not_damaged(hass, real_files):
    store = await start(hass)
    assert store.damaged is None
    await store.async_stop()
    assert not (real_files / KEY).exists()


async def test_forget(hass, real_files):
    store = await start(hass)
    await store.async_save(0, blank_settings())
    assert (real_files / KEY).exists()
    await store.async_stop()
    await async_forget_settings(hass)
    assert not (real_files / KEY).exists()


# ----- Devices and trackers -----


async def test_one_camera_is_one_device(hass, home):
    person = home.add("binary_sensor.hall_person", device="Hall camera")
    moving = home.add("binary_sensor.hall_moving", device="Hall camera")
    other = home.add("binary_sensor.lounge", device="Lounge sensor")
    assert device_key(hass, person) == device_key(hass, moving) != device_key(hass, other)
    # A zone of an alarm panel that was given its own area.
    kitchen = ar.async_get(hass).async_create("Kitchen").id
    er.async_get(hass).async_update_entity("binary_sensor.hall_moving", area_id=kitchen)
    assert device_key(hass, person) != device_key(hass, moving)


async def test_read_place(hass, home):
    hass.states.async_set("zone.home", "0", {"friendly_name": "Rose Cottage"})
    hass.states.async_set("zone.garden", "0", {"friendly_name": "Garden"})

    def read(state, entity_id="device_tracker.phone", **attributes):
        home.say(entity_id, state, **attributes)
        return read_place(hass, hass.states.get(entity_id))

    assert read("home", source_type="router") == (True, None, False)
    assert read("not_home", source_type="router") == (False, None, False)
    assert read("Rose Cottage", source_type="gps").home is True
    assert read("Garden", source_type="gps", in_zones=["zone.garden", "zone.home"]).home is True
    assert read("Work", source_type="gps").home is False
    assert read("unavailable").home is None and read("unknown").home is None
    assert read_place(hass, None).home is None
    seen = read("Work", source_type="gps", last_seen="2030-01-10T17:00:00+00:00")
    assert seen.own_time and home.now - seen.seen == 3 * 3600
    assert read("Work", source_type="gps", last_seen="soon").seen == home.now
    # A person repeats their tracker, and so does the age.
    read("Work", source_type="gps", last_seen="2030-01-10T17:00:00+00:00")
    sam = read("not_home", "person.sam", source="device_tracker.phone", latitude=1)
    assert home.now - sam.seen == 3 * 3600


# ----- Setup -----


async def test_checks_lead_to_the_answer(hass):
    chosen = settings(
        areas=[area("way_in", "Back door", id="k1")],
        people=[{"id": "p1", "name": "Alex", "refs": []}],
        away={"phones": []},
    )
    checks = setup_checks(hass, chosen, code_set=False)
    where = {
        (check["name"], check.get("step"), check.get("area"), check.get("field"))
        for check in checks
        if not check["ok"]
    }
    assert where == {
        ("Back door", "areas", "k1", "opens"),
        ("Indoors", "areas", None, None),
        ("Phones", "sound", None, "night_phones"),
        ("Phones", "sound", None, "away_phones"),
        ("Sirens", "sound", None, "sirens"),
        ("Code", "modes", None, "code"),
        ("Alex", "modes", None, "people/p1"),
    }


async def test_a_break_in_siren_outside_is_worth_a_warning(hass, home):
    areas = ar.async_get(hass)
    garden, hall = areas.async_create("Garden").id, areas.async_create("Hall").id

    def put(entity_id, room, device=None):
        ref = home.add(entity_id, device=device)
        er.async_get(hass).async_update_entity(entity_id, name=entity_id, area_id=room)
        return ref

    def sounder(ref):
        return {"id": ref["entity_id"].split(".")[1], "ref": ref}

    shared, listed, near, indoors = (
        home.add("siren.shared", device="Porch camera"),
        home.add("switch.porch_camera_siren", device="Porch camera"),
        put("siren.shed", garden),
        put("siren.hall", hall),
    )
    chosen = settings(
        areas=[
            area("front", "Porch", people=[put("binary_sensor.bell", hall)]),
            area("private", "Garden", people=[put("binary_sensor.garden", garden)]),
            area("car", "Car", sirens=[sounder(listed)]),
            area("inside", "Hall", people=[put("binary_sensor.hall", hall)]),
        ],
        sirens=[sounder(ref) for ref in (shared, near, indoors)],
    )
    warned = [text for name, text in failing(setup_checks(hass, chosen)) if name == "Sirens"]
    assert sorted(warned) == [
        f"{name} looks like it’s outside. It would sound for a break-in and may disturb neighbours."
        for name in ("Shared", "siren.shed")
    ]


def failing(checks):
    return {(check["name"], check["text"]) for check in checks if not check["ok"]}


async def test_checks_on_nothing_chosen(hass):
    names = {name for name, _ in failing(setup_checks(hass, blank_settings(), code_set=False))}
    assert names == {"Areas", "Indoors", "Phones", "Sirens", "Code", "People"}
    assert "Code" not in {check["name"] for check in setup_checks(hass, blank_settings())}


async def test_checks_find_each_problem(hass, home):
    gone = home.add("binary_sensor.side_gate")
    er.async_get(hass).async_remove("binary_sensor.side_gate")
    hass.states.async_remove("binary_sensor.side_gate")
    off = home.add("binary_sensor.shed", None)
    er.async_get(hass).async_update_entity(
        "binary_sensor.shed", disabled_by=er.RegistryEntryDisabler.USER
    )
    old = home.add(
        "device_tracker.sam", "Work", source_type="gps", last_seen="2030-01-10T10:00:00+00:00"
    )
    chosen = settings(
        areas=[
            area("front", "Driveway", people=[home.add("binary_sensor.drive", "unavailable")]),
            area("private", "Side", movement=[gone, off], hand_siren=True),
            area("way_in", "Back door"),
            area("car", "Car", opens=[home.add("lock.car", "locked")]),
            area(
                "inside",
                "Hall",
                people=[home.add("binary_sensor.hall_person", device="Hall camera")],
                movement=[home.add("binary_sensor.hall_moving", device="Hall camera")],
            ),
        ],
        people=[
            {"id": "a", "name": "Sam", "refs": [old]},
            {"id": "b", "name": "Alex", "refs": []},
        ],
        night={"phones": ["no-such-phone"]},
    )
    found = failing(setup_checks(hass, chosen, code_set=True))
    assert found == {
        ("Driveway", "Drive isn’t answering."),
        ("Side", "Side gate is no longer in Home Assistant."),
        ("Side", "Shed is turned off in Home Assistant."),
        ("Side", "The siren button is on, but no siren has been chosen for it."),
        ("Back door", "There is no sensor or lock here, so Lookout can’t tell if it opens."),
        (
            "Car",
            "This car has no location, so Lookout can’t tell when it’s out. "
            "It will always be watched.",
        ),
        (
            "Indoors",
            "Only one device watches indoors. It takes two to confirm someone is inside, "
            "so sirens won’t sound unless a door opens too.",
        ),
        ("Phones", "No phone has been chosen for Away."),
        ("Phones", "A chosen phone is no longer in Home Assistant."),
        ("Sirens", "No siren has been chosen, so a break-in only alerts phones and speakers."),
        ("Sam", "Sam hasn’t updated its location for 10 hours."),
        ("Alex", "Alex has no tracker, so Lookout can’t tell when everyone is out."),
    }


async def test_options(hass, home):
    phones = MockConfigEntry(domain="mobile_app")
    phones.add_to_hass(hass)
    phone = dr.async_get(hass).async_get_or_create(
        config_entry_id=phones.entry_id, identifiers={("mobile_app", "x")}, name="Sam’s phone"
    )
    door = home.add("binary_sensor.back_door", device="Back door")
    hall = ar.async_get(hass).async_create("Hall").id
    er.async_get(hass).async_update_entity(
        "binary_sensor.back_door", name="Back door contact", area_id=hall
    )
    home.add("vacuum.robot")
    home.add("light.hidden")
    er.async_get(hass).async_update_entity("light.hidden", hidden_by=er.RegistryEntryHider.USER)
    home.say("siren.old", "off", friendly_name="Old siren")
    home.add("tts.voice", "unknown")
    options = setup_options(hass, [MockUser(name="Sam", is_owner=True), MockUser(name="Tablet")])
    by_id = {entity["entity_id"]: entity for entity in options["entities"]}
    assert set(by_id) == {"binary_sensor.back_door", "siren.old", "tts.voice"}
    assert by_id["binary_sensor.back_door"]["id"] == door["id"]
    assert by_id["binary_sensor.back_door"]["area"] == hall
    assert by_id["siren.old"] == {
        "id": None,
        "entity_id": "siren.old",
        "name": "Old siren",
        "domain": "siren",
        "device_class": None,
        "area": None,
        "platform": None,
    }
    assert options["phones"] == [{"id": phone.id, "name": "Sam’s phone"}]
    assert [(user["name"], user["admin"]) for user in options["users"]] == [
        ("Sam", True),
        ("Tablet", False),
    ]
    assert [voice["entity_id"] for voice in options["voices"]] == ["tts.voice"]


async def test_loading_before_home_assistant_has_started(hass, home):
    store = await start(hass)
    await store.async_save(0, settings(upstairs=[home.add("binary_sensor.landing")]))
    await store.async_stop()
    hass.set_state(CoreState.starting)
    store = await start(hass)
    assert store.settings["upstairs"][0]["entity_id"] == "binary_sensor.landing"
