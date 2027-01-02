"""Who may do what, entities, Repairs, and leaving nothing behind."""

import json
import re
from datetime import datetime
from pathlib import Path
from zoneinfo import ZoneInfo

import pytest
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir

from custom_components.house_lookout import wording
from custom_components.house_lookout.const import ALERTS, DOMAIN
from custom_components.house_lookout.diagnostics import async_get_config_entry_diagnostics
from custom_components.house_lookout.engine.types import Level
from custom_components.house_lookout.lookout import LOOKOUT
from custom_components.house_lookout.routine import in_window

from .conftest import CODE
from .test_life import away, break_in, night

PANEL = "alarm_control_panel.house_lookout"


async def arm(home, service, code=None, user=None):
    from homeassistant.core import Context

    data = {"entity_id": PANEL} | ({"code": code} if code else {})
    context = Context(user_id=home.users[user].id) if user else None
    await home.hass.services.async_call(
        "alarm_control_panel", service, data, blocking=True, context=context
    )
    await home.settle()


async def test_setup_is_for_administrators(home):
    await home.start()
    settings = (await home.ok("sam", "setup/get"))["settings"]
    asks = [
        ("setup/get", {}),
        ("setup/save", {"revision": 1, "settings": settings}),
        ("setup/code", {"code": "9999"}),
        ("setup/test", {"what": "all"}),
        ("setup/check", {"settings": settings}),
        ("setup/finish", {}),
    ]
    for command, fields in asks:
        assert await home.refused("alex", command, **fields) == "not_allowed", command
    assert await home.lookout.code.async_check("x", CODE)
    checks = (await home.ok("sam", "setup/check", settings=settings))["checks"]
    assert checks
    old = await home.refused("sam", "setup/save", revision=99, settings=settings)
    assert old == "conflict"
    settings["areas"][0]["kind"] = "moon"
    assert await home.refused("sam", "setup/save", revision=1, settings=settings) == "invalid"
    assert await home.refused("sam", "setup/code", code="12") == "invalid"


async def test_the_code_and_each_account(home):
    await home.start()
    page = {who: home.lookout.page(home.users[who]) for who in home.users}
    assert [page[who]["needs_code"] for who in ("sam", "alex", "tablet")] == [False, True, True]
    assert page["tablet"]["admin"] and page["tablet"]["tablet"]
    await home.ok("tablet", "security/mode", mode="away")
    # Away to Night, and off, need it. The other way doesn't.
    assert await home.refused("alex", "security/mode", mode="night") == "wrong_code"
    assert await home.refused("alex", "security/mode", mode="off") == "wrong_code"
    await home.ok("alex", "security/mode", mode="night", code=CODE)
    await home.ok("alex", "security/mode", mode="away")
    await home.ok("sam", "security/mode", mode="night")
    await home.ok("sam", "security/mode", mode="off")
    assert home.mode == "off"


async def test_whose_sidebar_is_hidden(home):
    """Nobody's until it's chosen. Then wall tablets', and everyone's who isn't an administrator."""
    await home.start()
    names = ("sam", "alex", "tablet")

    def hidden():
        return [home.lookout.page(home.users[who])["hide_sidebar"] for who in names]

    assert home.users["tablet"].is_admin and hidden() == [False, False, False]
    client = await home.client("alex")
    await client.send_json_auto_id({"type": f"{DOMAIN}/security/subscribe"})
    assert (await client.receive_json())["success"]
    assert (await client.receive_json())["event"]["hide_sidebar"] is False
    found = await home.ok("sam", "setup/get")
    changed = found["settings"] | {"hide_sidebar": True}
    await home.ok("sam", "setup/save", revision=found["revision"], settings=changed)
    assert hidden() == [False, True, True]
    # A page that is already open hears about it, within half a second.
    await home.wait(1)
    while not (await client.receive_json())["event"]["hide_sidebar"]:
        pass


async def test_wrong_codes_wait_for_each_account(home):
    await home.start()
    await home.ok("sam", "security/mode", mode="away")
    found = []
    for _ in range(8):
        found.append(await home.refused("alex", "security/mode", mode="off", code="0000"))
    assert found[0] == "wrong_code" and found[-1] == "wait"
    # Even the right one waits. Another account doesn't.
    assert await home.refused("alex", "security/mode", mode="off", code=CODE) == "wait"
    assert home.mode == "away"
    await home.ok("tablet", "security/mode", mode="off", code=CODE)


async def test_no_code_set(home):
    """Then only an administrator can, and nothing counts as the code."""
    await home.start(code=False)
    await home.ok("alex", "security/mode", mode="away")
    for code in (None, "", CODE):
        assert await home.refused("alex", "security/mode", mode="off", code=code) == "not_allowed"
        with pytest.raises(ServiceValidationError):
            await arm(home, "alarm_disarm", code)
    # The tablet's account can't choose a code to get in with, as Sam can turn it off.
    assert await home.refused("tablet", "setup/code", code="1111") == "not_allowed"
    await home.ok("sam", "security/mode", mode="off")


async def test_strange_messages_are_refused(home):
    await home.start()
    strange = [
        ("security/mode", {"mode": "asleep"}),
        ("security/mode", {"mode": "off", "code": 1234}),
        ("security/mode", {"mode": "off", "code": "1" * 5000}),
        ("security/mode", {"mode": "off", "more": 1}),
        ("security/press", {"press": "explode"}),
        ("security/press", {"press": "hand_siren", "area": ["drive"]}),
        ("security/history", {"from": "x", "to": 5}),
        ("security/history", {"from": -1, "to": 1e300}),
        ("setup/save", {"revision": "1", "settings": {}}),
        ("setup/save", {"revision": 1, "settings": []}),
        ("setup/test", {"what": "door", "target": "x"}),
        ("setup/test", {"what": "siren", "target": "x" * 999}),
    ]
    for command, fields in strange:
        assert await home.refused("sam", command, **fields) == "invalid_format", fields
    assert await home.refused("sam", "setup/test", what="siren") == "invalid"
    assert await home.refused("sam", "security/press", press="sound_again") == "invalid"
    hand = {"press": "hand_siren", "area": "hall"}
    assert await home.refused("sam", "security/press", **hand) == "invalid"
    assert home.called("siren.turn_on") == 0


async def test_the_page_is_told_at_once_and_not_too_often(home):
    await home.start()
    client = await home.client("alex")
    await client.send_json_auto_id({"type": f"{DOMAIN}/security/subscribe"})
    assert (await client.receive_json())["success"]
    first = (await client.receive_json())["event"]
    assert first["ready"] and first["mode"] == "off" and first["needs_code"]
    assert {area["text"] for area in first["areas"]} == {"Closed", "Locked", "Nobody there"}
    text = json.dumps(first)
    assert CODE not in text and "hook_" not in text and "latitude" not in text
    shown = []
    home.lookout.async_listen(shown.append)
    home.lookout.set_mode("night")
    assert len(shown) == 1  # A change of mode doesn't wait.
    for _ in range(20):
        home.on("drive_person")
        home.off("drive_person")
    await home.settle()
    assert len(shown) <= 3
    assert (await client.receive_json())["event"]["mode"] == "night"


async def test_the_siren_by_hand(home):
    await home.start()
    await home.ok("alex", "security/press", press="hand_siren", area="drive")
    await home.settle()
    assert home.hass.states.get("siren.outside").state == "on"
    page = home.lookout.page(home.users["alex"])
    assert page["sirens"]["area"] == "drive" and page["level"] == "quiet"
    await home.ok("alex", "security/press", press="stop_hand_siren")
    assert home.hass.states.get("siren.outside").state == "off"


async def test_pictures_need_signing_in(home, hass_client_no_auth):
    await home.start()
    await night(home)
    home.on("drive_person")
    await home.wait(35)
    event = next(e for e in await home.history("alex") if e["area"] == "drive")
    signed = event["picture"]
    plain = signed.split("?")[0]
    stranger = await hass_client_no_auth()
    assert (await stranger.get(plain)).status == 403
    answer = await stranger.get(signed)
    assert answer.status == 200 and (await answer.read()).startswith(b"from camera.")
    assert "no-store" in answer.headers["Cache-Control"]
    signed_in = {"Authorization": f"Bearer {await home.token('alex')}"}
    assert (await stranger.get(plain, headers=signed_in)).status == 200
    for bad in ("0" * 32, "..%2F..%2Fsecrets", "%2Fetc%2Fpasswd", "A" * 32, "x"):
        assert (await stranger.get(f"/api/{DOMAIN}/picture/{bad}", headers=signed_in)).status in (
            400,
            404,
        )
    # Nothing says where the file is.
    assert "incident" not in event and "pictures" not in event


async def test_entities_follow(home):
    await home.start()
    state = home.hass.states.get
    assert state(PANEL).state == "disarmed"
    await arm(home, "alarm_arm_away", user="alex")
    assert state(PANEL).state == "arming" and state(PANEL).attributes["changed_by"] == "Alex"
    await home.wait(130)
    assert state(PANEL).state == "armed_away"
    assert state("sensor.house_lookout_status").state == "quiet"
    assert state("sensor.house_lookout_reason").state.startswith("All quiet. ")
    home.on("drive_person")
    await home.settle()
    assert state("binary_sensor.house_lookout_someone_outside").state == "on"
    home.off("drive_person")
    await break_in(home)
    assert state(PANEL).state == "triggered"
    assert state("sensor.house_lookout_status").state == "break_in"
    alert = state("event.house_lookout_latest_alert")
    assert alert.attributes["event_type"] == "break_in"
    assert alert.attributes["title"] == "Possible break-in"
    devices = {
        entry.device_id
        for entry in er.async_entries_for_config_entry(er.async_get(home.hass), home.entry.entry_id)
    }
    assert len(devices) == 1
    device = dr.async_get(home.hass).async_get(devices.pop())
    assert device.name == "House Lookout"


async def test_no_entity_weakens_the_code(home):
    await home.start()
    await arm(home, "alarm_arm_away")
    for service in ("alarm_disarm", "alarm_arm_night"):
        for code in (None, "0000"):
            # Not even for an administrator: entities can't tell who is asking.
            with pytest.raises(ServiceValidationError):
                await arm(home, service, code, user="sam")
    assert home.mode == "away"
    button = {"entity_id": "button.house_lookout_test_everything_quietly"}
    with pytest.raises(ServiceValidationError):
        await home.hass.services.async_call("button", "press", button, blocking=True)
    for _ in range(9):
        with pytest.raises(ServiceValidationError):
            await arm(home, "alarm_disarm", "0000")
    with pytest.raises(ServiceValidationError, match="Too many"):
        await arm(home, "alarm_disarm", CODE)
    await home.wait(1000, 60)
    await arm(home, "alarm_disarm", CODE)
    assert home.mode == "off"


async def test_tests(home):
    await home.start()
    results = (await home.ok("sam", "setup/test", what="light", target="drive"))["results"]
    assert results and all({"name", "ok", "text"} <= set(each) for each in results)
    await home.ok("sam", "security/mode", mode="away")
    await home.wait(130)
    await break_in(home)
    assert await home.refused("sam", "setup/test", what="all") == "wait"


async def test_words_exist_for_every_alert():
    strings = Path(wording.__file__).parent
    texts = json.loads((strings / "strings.json").read_text())
    assert texts == json.loads((strings / "translations/en.json").read_text())
    states = texts["entity"]["event"]["alert"]["state_attributes"]["event_type"]["state"]
    assert set(states) == set(ALERTS)
    assert set(ALERTS) <= set(wording._MESSAGES)
    assert set(texts["entity"]["sensor"]["status"]["state"]) == {str(level) for level in Level}


async def test_repairs(home):
    await home.start()
    issues = ir.async_get(home.hass)
    assert not [key for key in issues.issues if key[0] == DOMAIN]
    er.async_get(home.hass).async_remove("binary_sensor.drive_person")
    home.hass.states.async_remove("binary_sensor.drive_person")
    await home.wait(1800, 60)
    assert issues.async_get_issue(DOMAIN, "missing_devices") is None
    await home.wait(1900, 60)
    assert issues.async_get_issue(DOMAIN, "missing_devices")


async def test_nobody_can_turn_it_off(home):
    home.settings["tablets"].append(
        {"id": "t2", "name": "Den tablet", "user_id": home.users["sam"].id}
    )
    others = [
        u
        for u in await home.hass.auth.async_get_users()
        if u.id not in {user.id for user in home.users.values()}
        and u.is_admin
        and not u.system_generated
    ]
    assert len(others) == 1  # The test library's own.
    others[0].is_active = False
    await home.start(code=False)
    issues = ir.async_get(home.hass)
    assert issues.async_get_issue(DOMAIN, "nobody_can_turn_off")
    await home.ok("sam", "setup/code", code="1357")
    assert issues.async_get_issue(DOMAIN, "nobody_can_turn_off") is None


async def test_damaged_settings_guard_nothing_and_say_so(home):
    await home.start(areas="nonsense")
    page = home.lookout.page(home.users["alex"])
    assert page["protected"] == "off" and page["problems"]
    assert page["headline"] == "Lookout isn’t guarding anything"
    assert ir.async_get(home.hass).async_get_issue(DOMAIN, "damaged_settings")


async def test_damaged_memory_turns_off_and_says_so(home):
    await home.start()
    await home.ok("sam", "security/mode", mode="away")
    await home.unload()
    home.storage[f"{DOMAIN}.memory"]["data"] = {"engine": {"mode": 5}, "memo": []}
    assert await home.hass.config_entries.async_setup(home.entry.entry_id)
    await home.settle()
    assert home.mode == "off"
    assert any("lost track" in each["text"] for each in home.lookout.problems())


async def test_diagnostics_name_nobody(home):
    await home.start()
    found = json.dumps(await async_get_config_entry_diagnostics(home.hass, home.entry))
    for secret in ("Sam", "Alex", "drive", "Drive", "Hall", "siren.", "binary_sensor", CODE):
        assert secret not in found, secret
    assert not re.search(r"[0-9a-f]{32}", found)


async def test_unload_and_stop_leave_nothing(home):
    await home.start()
    before = home.hass.bus.async_listeners()
    await away(home)
    await break_in(home)
    assert home.hass.states.get("siren.hall").state == "on"
    await home.unload()
    assert home.hass.states.get("siren.hall").state == "off" and LOOKOUT not in home.hass.data
    assert home.hass.bus.async_listeners().get("state_changed", 0) < before["state_changed"]
    calls = len(home.calls)
    home.on("hall")
    await home.wait(120)
    assert len(home.calls) == calls
    # What it knew is still there.
    assert await home.hass.config_entries.async_setup(home.entry.entry_id)
    await home.settle()
    assert home.mode == "away"
    home.hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await home.settle()
    assert not home.lookout._running and home.lookout._timer is None


async def test_removing_deletes_everything(home):
    await home.start()
    await night(home)
    home.on("drive_person")
    await home.wait(35)
    folder = Path(home.hass.config.path(DOMAIN))
    assert list(folder.rglob("*.jpg"))
    await home.unload()
    kept = [key for key in home.storage if key.startswith(DOMAIN)]
    assert len(kept) >= 4
    await home.hass.config_entries.async_remove(home.entry.entry_id)
    await home.settle()
    assert [key for key in home.storage if key.startswith(DOMAIN)] == []
    assert not folder.exists()


@pytest.mark.parametrize(
    ("zone", "when", "start", "end", "inside"),
    [
        ("Europe/London", "2030-01-10 23:30", "23:00", "06:00", True),
        ("Europe/London", "2030-01-11 05:59", "23:00", "06:00", True),
        ("Europe/London", "2030-01-11 06:00", "23:00", "06:00", False),
        ("Europe/London", "2030-01-10 12:00", "23:00", "06:00", False),
        # Clocks forward: 01:30 never happens in London, nor 02:30 in New York. It ends an
        # hour later by the clock, when as much time has passed as on other nights.
        ("Europe/London", "2030-03-31 02:29", "23:00", "01:30", True),
        ("Europe/London", "2030-03-31 02:30", "23:00", "01:30", False),
        ("Europe/London", "2030-03-31 00:59", "23:00", "01:30", True),
        ("America/New_York", "2030-03-10 03:30", "23:00", "02:30", False),
        ("America/New_York", "2030-03-10 01:59", "23:00", "02:30", True),
        # Clocks back.
        ("Europe/London", "2030-10-27 05:00", "23:00", "06:00", True),
        ("America/New_York", "2030-11-03 06:30", "23:00", "06:00", False),
    ],
)
def test_night_by_the_clock(zone, when, start, end, inside):
    at = datetime.fromisoformat(when).replace(tzinfo=ZoneInfo(zone))
    assert in_window(start, end, at.timestamp(), ZoneInfo(zone)) is inside


async def test_night_by_itself(home):
    """It turns itself on and off, isn't fooled by a restart, and lets people decide."""
    await home.hass.config.async_set_time_zone("Europe/London")
    await home.start(night_on={"how": "time", "from": "21:10", "to": "21:40"})
    await home.wait(300, 15)
    assert home.mode == "off"
    await home.wait(330, 15)
    assert home.mode == "night"
    await home.restart()
    assert home.mode == "night"
    await home.ok("sam", "security/mode", mode="off")
    await home.wait(60)
    await home.restart()
    await home.wait(60)
    assert home.mode == "off"  # Sam turned it off, so it stays off tonight.


async def test_when_lookout_is_the_main_page_of_a_tablet(home):
    """While Night is on, and between its own times, which never turn Night on."""
    await home.hass.config.async_set_time_zone("Europe/London")
    await home.start(tablet_night={"how": "time", "from": "21:10", "to": "21:40"}, tablet_return=30)

    def shown():
        return [home.lookout.page(home.users[who])["tablet_night"] for who in ("sam", "tablet")]

    assert home.lookout.page(home.users["tablet"])["tablet_return"] == 30
    assert shown() == [False, False]
    await home.wait(630, 15)
    assert shown() == [False, True] and home.mode == "off"
    await home.wait(1800, 15)
    assert shown() == [False, False] and home.mode == "off"
    await home.ok("sam", "security/mode", mode="night")
    assert shown() == [False, True]


async def test_night_follows_something(home):
    switch = home.ref("input_boolean.bedtime")
    await home.start(night_on={"how": "follow", "follow": switch, "follow_state": "on"})
    home.say("input_boolean.bedtime", "on")
    await home.wait(16)
    assert home.mode == "night"
    home.say("input_boolean.bedtime", "unavailable")
    await home.wait(30)
    assert home.mode == "night"
    home.say("input_boolean.bedtime", "off")
    await home.wait(16)
    assert home.mode == "off"
