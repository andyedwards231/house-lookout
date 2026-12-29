"""Phones and their buttons."""

from __future__ import annotations

import asyncio

import pytest
from conftest_d import (  # noqa: F401
    fail,
    hang,
    home_fixture,
    mock_bluetooth_adapters,
    phones_fixture,
    quick_fixture,
    settings,
    until,
)
from homeassistant.setup import async_setup_component

from custom_components.house_lookout import notify
from custom_components.house_lookout.engine.types import Clear, Level, Mode, Press, Pressed, Tell


@pytest.fixture
async def told(hass, home, phones, quick, monkeypatch):
    """A Phones, with what it passed on."""
    assert await async_setup_component(hass, "http", {})
    monkeypatch.setattr(notify, "_SEND", 0.1)
    clock = {"now": 1000.0}
    pressed = []
    both = {"phones": [phones["sam"], phones["alex"]]}
    made = notify.Phones(
        hass,
        settings(night=both, away={"phones": [phones["sam"]]}, backup=[phones["alex"]]),
        lambda link: link["entity_id"],
        home.problem,
        lambda press, device: pressed.append((press, device)),
        lambda incident: f"/api/house_lookout/picture/{incident}" if incident == "i1" else None,
        lambda: clock["now"],
    )
    made.async_start()
    made.pressed, made.clock, made.sent = pressed, clock, phones["sent"]
    made.odd, made.ids = phones["odd"], phones
    yield made
    made.async_stop()


def tell(key="lingering", **more):
    more = {"level": Level.LINGERING, "mode": Mode.NIGHT, "incident": "i1", "area": "k1", **more}
    return Tell(key, **more)


async def sam(told, count=1):
    await until(lambda: len(told.sent.get("mobile_app_sam", [])) >= count)
    return told.sent["mobile_app_sam"][-1]


async def alex(told, count=1):
    await until(lambda: len(told.sent.get("mobile_app_alex", [])) >= count)
    return told.sent["mobile_app_alex"][-1]


async def test_first_alert_on_an_iphone(told):
    told.do(tell(buttons=(Press.FINE, Press.HAND_SIREN), params={"seconds": 30}))
    message = await sam(told)
    data = message["data"]
    assert message["title"] == "Someone is on the driveway"
    assert data["push"]["interruption-level"] == "time-sensitive"
    assert data["tag"] == "house-lookout-i1"
    assert data["entity_id"] == "camera.drive"
    assert data["url"] == "/house-lookout?tab=lookout"
    assert data["image"].startswith("/api/house_lookout/picture/i1?authSig=")
    fine, siren = data["actions"]
    assert (fine["authenticationRequired"], fine["destructive"]) == (False, False)
    assert (siren["authenticationRequired"], siren["destructive"]) == (True, True)


async def test_urgent_on_both(told):
    told.do(tell("break_in", urgent=True, level=Level.BREAK_IN, buttons=(Press.STOP,)))
    data = (await sam(told))["data"]
    assert data["push"]["sound"] == {"name": "default", "critical": 1, "volume": 1.0}
    assert data["actions"][0]["authenticationRequired"] is True
    data = (await alex(told))["data"]
    assert (data["channel"], data["priority"], data["ttl"]) == ("alarm_stream", "high", 0)
    assert data["actions"] == [
        {"action": "URI", "title": "Open Lookout", "uri": "/house-lookout?tab=lookout"}
    ]


async def test_android_can_say_fine_but_not_stop(hass, told):
    buttons = (Press.FINE, Press.ITS_ME, Press.HAND_SIREN)
    told.do(tell(buttons=buttons))
    actions = (await alex(told))["data"]["actions"]
    assert [each["title"] for each in actions] == ["It’s fine", "Open Lookout"]
    token = actions[0]["action"].split(".")[2]
    for press in ("its_me", "stop", "hand_siren"):
        tap(hass, f"HOUSE_LOOKOUT.{press}.{token}")
    await hass.async_block_till_done()
    assert not told.pressed


async def test_no_picture_yet_uses_the_camera(told):
    told.do(tell(incident="i2"))
    image = (await sam(told))["data"]["image"]
    assert image.startswith("/api/camera_proxy/camera.drive?authSig=")


async def test_who_is_told(told):
    told.do(tell(mode=Mode.AWAY))
    await sam(told)
    await asyncio.sleep(0.05)
    assert "mobile_app_alex" not in told.sent
    told.do(tell(mode=Mode.AWAY, backup=True))
    await alex(told)
    told.do(tell("fault", mode=Mode.OFF, level=Level.QUIET, incident=None))
    data = (await alex(told, 2))["data"]
    assert data["channel"] == "House Lookout"
    assert "image" not in data
    assert len(told.sent["mobile_app_alex"]) == 2
    told.do(tell(phone=False))
    await asyncio.sleep(0.05)
    assert len(told.sent["mobile_app_alex"]) == 2


def tap(hass, action, context=None):
    hass.bus.async_fire("mobile_app_notification_action", {"action": action}, context=context)


async def test_a_button_works_once_and_says_who(hass, told, hass_admin_user):
    from homeassistant.core import Context

    told.do(tell(buttons=(Press.FINE, Press.HAND_SIREN)))
    fine, siren = [each["action"] for each in (await sam(told))["data"]["actions"]]
    tap(hass, siren, Context(user_id=hass_admin_user.id))
    tap(hass, siren)
    tap(hass, fine)
    await hass.async_block_till_done()
    assert told.pressed == [
        (Pressed(Press.HAND_SIREN, hass_admin_user.name, "k1"), told.ids["sam"])
    ]


async def test_the_phones_name_when_the_person_is_not_known(hass, told):
    told.do(tell(buttons=(Press.FINE,)))
    tap(hass, (await sam(told))["data"]["actions"][0]["action"])
    await hass.async_block_till_done()
    assert told.pressed[0][0] == Pressed(Press.FINE, "Sam’s phone")


async def test_made_up_and_old_buttons_do_nothing(hass, told):
    told.do(tell("entry", buttons=(Press.ITS_ME, Press.FINE)))
    its_me, fine = [each["action"] for each in (await sam(told))["data"]["actions"]]
    for action in ("", "REPLY", "HOUSE_LOOKOUT.stop.guess", its_me.replace("its_me", "stop")):
        tap(hass, action)
    told.clock["now"] += 301
    tap(hass, its_me)  # The countdown is long over.
    await hass.async_block_till_done()
    assert not told.pressed
    told.clock["now"] += 3600
    tap(hass, fine)
    await hass.async_block_till_done()
    assert not told.pressed


async def test_clear_removes_it_and_ends_its_buttons(hass, told):
    told.do(tell(buttons=(Press.FINE,)))
    action = (await sam(told))["data"]["actions"][0]["action"]
    await alex(told)
    told.do(Clear("i1"))
    message = await sam(told, 2)
    assert message["message"] == "clear_notification"
    assert message["data"]["tag"] == "house-lookout-i1"
    assert (await alex(told, 2))["message"] == "clear_notification"
    tap(hass, action)
    await hass.async_block_till_done()
    assert not told.pressed
    told.do(Clear("never-sent"))


@pytest.mark.parametrize("trouble", [hang, fail])
async def test_one_phone_failing_does_not_hold_up_the_other(told, home, trouble):
    told.odd["mobile_app_sam"] = trouble
    told.do(tell())
    await until(lambda: "mobile_app_alex" in told.sent, 0.09)
    await until(lambda: home.problems)
    assert home.problems == {f"phone:{told.ids['sam']}": "Sam’s phone didn’t get an alert."}
    del told.odd["mobile_app_sam"]
    told.do(tell())
    await until(lambda: not home.problems)


async def test_an_urgent_alert_is_tried_again(told, home, monkeypatch):
    real = asyncio.sleep
    monkeypatch.setattr(notify.asyncio, "sleep", lambda seconds: real(min(seconds, 0.02)))
    told.odd["mobile_app_sam"] = fail
    told.do(tell(urgent=True))
    await sam(told, 2)
    del told.odd["mobile_app_sam"]
    await sam(told, 3)
    assert not home.problems


async def test_a_phone_that_is_gone_is_reported(hass, told, home):
    hass.data["mobile_app"]["notify"].registered_targets.pop("mobile_app_sam")
    told.settings["night"]["phones"].append("deleted")
    told.do(tell())
    await alex(told)
    assert set(home.problems) == {f"phone:{told.ids['sam']}", "phone:deleted"}


async def test_a_signed_picture_opens_without_signing_in(hass, told, hass_client_no_auth):
    from homeassistant.components.http import HomeAssistantView

    class Picture(HomeAssistantView):
        url = "/api/house_lookout/picture/{key}"
        name = "test"

        async def get(self, request, key):
            return self.json(key)

    hass.http.register_view(Picture)
    told.do(tell())
    client = await hass_client_no_auth()
    path = (await sam(told))["data"]["image"]
    assert (await client.get(path)).status == 200
    assert (await client.get(path.split("?")[0])).status == 401


async def test_a_phone_test_is_silent(told):
    assert (await told.async_test_phone(told.ids["sam"]))[0]["ok"]
    assert (await sam(told))["data"]["push"] == {"sound": "none", "interruption-level": "passive"}
    told.odd["mobile_app_alex"] = fail
    results = await told.async_test_all()
    assert [(each["name"], each["ok"]) for each in results] == [
        ("Sam’s phone", True),
        ("Alex’s phone", False),
    ]
    assert not (await told.async_test_phone("gone"))[0]["ok"]
