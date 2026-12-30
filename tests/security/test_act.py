"""Sirens, lights, speech and the rest, on pretend devices that don't always behave."""

from __future__ import annotations

import asyncio
import time
import wave

import pytest
from conftest_d import (  # noqa: F401
    SIREN,
    answer,
    fail,
    hang,
    home_fixture,
    ignore,
    make_fixture,
    mock_bluetooth_adapters,
    quick_fixture,
    ref,
    until,
)
from homeassistant.core import Context

from custom_components.house_lookout import act
from custom_components.house_lookout.engine.types import (
    Level,
    LightFlash,
    LightOn,
    LightRestore,
    Mode,
    SirenOff,
    SirenOn,
    Step,
    Tell,
)

STORE = "house_lookout.sirens"


def on(area=None, seconds=100):
    return SirenOn(area, time.time() + seconds)


def saved(hass_storage):
    return hass_storage.get(STORE, {}).get("data", {}).get("sirens")


# ---------- Sirens ----------


async def test_break_in_sounds_every_break_in_siren_and_never_the_outside_one(
    hass, home, make, hass_storage
):
    actor = make()
    actor.do(on())
    await until(lambda: home.state("siren.hall") == home.state("switch.bell") == "on")
    await until(lambda: home.state("media_player.lounge") == "playing")
    data = home.sent("siren.turn_on")[0]
    assert data["volume_level"] == 0.8
    assert 95 <= data["duration"] <= 100
    played = home.sent("media_player.play_media")[0]
    assert played["media_content_id"] == (
        "http://192.0.2.1:8123/house_lookout_sounds/siren.wav?v=1"
    )
    assert set(saved(hass_storage)) == {"siren.hall", "switch.bell", "media_player.lounge"}

    actor.do(SirenOff())
    await until(lambda: saved(hass_storage) == {})
    assert home.state("siren.hall") == home.state("switch.bell") == "off"
    assert home.state("media_player.lounge") == "idle"
    assert hass.states.get("media_player.lounge").attributes["volume_level"] == 0.2
    assert not [each for each in home.calls if each[1] == "siren.outside"]
    assert not home.problems


async def test_hand_siren_sounds_only_that_area(home, make):
    actor = make()
    actor.do(on("k1"))
    await until(lambda: home.state("siren.outside") == "on")
    assert home.sent("siren.turn_on", "siren.outside")[0]["duration"] <= 60
    assert {each[1] for each in home.calls} == {"siren.outside"}


async def test_hand_siren_needs_the_area_to_allow_it(home, make):
    actor = make()
    actor.settings["areas"][0]["hand_siren"] = False
    actor.do(on("k1"))
    actor.do(on("nowhere"))
    await asyncio.sleep(0.05)
    assert not home.calls


async def test_only_what_the_siren_supports_is_sent(home, make):
    home.add("siren.hall", "off", supported_features=3)
    make().do(on())
    await until(lambda: home.state("siren.hall") == "on")
    assert home.sent("siren.turn_on")[0] == {"entity_id": "siren.hall"}


async def test_saved_before_anything_sounds(home, make, hass_storage, monkeypatch):
    seen = []

    async def look(call):
        seen.append(saved(hass_storage))
        home.obey(call)

    home.odd["siren.turn_on", "siren.hall"] = look
    make().do(on())
    await until(lambda: seen)
    assert "siren.hall" in seen[0]


async def test_a_disk_that_hangs_does_not_silence_the_sirens(home, make, monkeypatch):
    actor = make()

    async def stuck(data):
        await asyncio.sleep(100)

    monkeypatch.setattr(actor.sirens._store, "async_save", stuck)
    actor.do(on())
    await until(lambda: home.state("siren.hall") == "on")


@pytest.mark.parametrize("trouble", [hang, fail])
async def test_one_bad_siren_does_not_hold_up_the_others(home, make, trouble):
    home.odd["siren.turn_on", "siren.hall"] = trouble
    actor = make()
    actor.do(on())
    await until(lambda: home.state("switch.bell") == "on", 0.15)
    await until(lambda: home.state("media_player.lounge") == "playing", 0.15)
    await until(lambda: "siren_on:siren.hall" in home.problems)
    # And it keeps trying: the siren works again.
    del home.odd["siren.turn_on", "siren.hall"]
    await until(lambda: home.state("siren.hall") == "on", 5)
    await until(lambda: not home.problems)


async def test_off_wins_while_still_saving(home, make, hass_storage):
    actor = make()
    actor.do(on())
    actor.do(SirenOff())
    await until(lambda: saved(hass_storage) == {})
    assert not home.sent("siren.turn_on")
    assert not home.sent("switch.turn_on")


async def test_off_wins_over_a_turn_on_that_lands_late(hass, home, make, hass_storage):
    """The turn-on can't be called back, and reaches the siren after the off."""

    landed = []

    async def late(call):
        async def land():
            await asyncio.sleep(0.15)
            home.obey(call)
            landed.append(home.state("siren.hall"))

        hass.async_create_background_task(land(), "late")
        await asyncio.sleep(1000)

    home.odd["siren.turn_on", "siren.hall"] = late
    actor = make()
    actor.do(on())
    await until(lambda: home.sent("siren.turn_on"))
    actor.do(SirenOff())
    await until(lambda: home.sent("siren.turn_off"), 0.1)  # Not held up by the turn-on.
    await until(lambda: landed)
    assert landed == ["on"]  # Only for a moment, so it's noted as it happens.
    await until(lambda: home.state("siren.hall") == "off")
    await until(lambda: saved(hass_storage) == {})
    assert home.state("siren.hall") == "off"


async def test_off_gets_through_a_device_that_takes_one_call_at_a_time(home, make):
    one = asyncio.Lock()

    async def slow_on(call):
        async with one:
            await asyncio.sleep(1000)

    async def queued_off(call):
        async with one:
            home.obey(call)

    home.set("siren.hall", "on")
    home.odd["siren.turn_on", "siren.hall"] = slow_on
    home.odd["siren.turn_off", "siren.hall"] = queued_off
    actor = make()
    actor.do(on())
    await until(lambda: home.sent("siren.turn_on"))
    actor.do(SirenOff())
    await until(lambda: home.state("siren.hall") == "off", 0.15)


async def test_a_siren_that_ignores_off_is_asked_again_and_reported(home, make, hass_storage):
    home.odd["siren.turn_off", "siren.hall"] = ignore
    actor = make()
    actor.do(on())
    await until(lambda: home.state("siren.hall") == "on")
    actor.do(SirenOff())
    await until(lambda: "siren_off:siren.hall" in home.problems)
    assert "Turn it off by hand" in home.problems["siren_off:siren.hall"]
    assert len(home.sent("siren.turn_off")) > 3
    assert home.state("switch.bell") == "off"
    await until(lambda: set(saved(hass_storage)) == {"siren.hall"})  # Still saved.
    del home.odd["siren.turn_off", "siren.hall"]
    await until(lambda: saved(hass_storage) == {})
    assert home.state("siren.hall") == "off"
    await until(lambda: not home.problems)


@pytest.mark.parametrize("trouble", [hang, fail])
async def test_off_that_hangs_or_fails_is_tried_again(home, make, trouble):
    actor = make()
    actor.do(on())
    await until(lambda: home.state("siren.hall") == "on")
    home.odd["siren.turn_off", "siren.hall"] = trouble
    actor.do(SirenOff())
    await until(lambda: home.state("switch.bell") == "off", 0.1)
    await until(lambda: len(home.sent("siren.turn_off")) >= 2)
    del home.odd["siren.turn_off", "siren.hall"]
    await until(lambda: home.state("siren.hall") == "off")


async def test_everything_stops_at_the_end_without_being_told(home, make, hass_storage):
    make().do(on(seconds=0.3))
    await until(lambda: home.state("siren.hall") == "on")
    await until(lambda: home.state("media_player.lounge") == "playing")
    await until(lambda: saved(hass_storage) == {})
    assert home.state("siren.hall") == home.state("switch.bell") == "off"
    assert home.state("media_player.lounge") == "idle"


async def test_an_end_too_far_away_is_brought_forward(home, make):
    actor = make()
    actor.do(on(seconds=99999))
    await until(lambda: home.state("siren.hall") == "on")
    assert home.sent("siren.turn_on")[0]["duration"] <= 180


async def test_an_end_already_past_sounds_nothing(home, make):
    make().do(on(seconds=-1))
    await asyncio.sleep(0.05)
    assert not home.calls


async def test_sound_again_after_off(home, make):
    actor = make()
    actor.do(on())
    await until(lambda: home.state("siren.hall") == "on")
    actor.do(SirenOff())
    actor.do(on())
    await until(lambda: len(home.sent("siren.turn_on")) == 2)
    await asyncio.sleep(0.2)
    assert home.state("siren.hall") == home.state("switch.bell") == "on"
    assert home.state("media_player.lounge") == "playing"


async def test_the_sound_repeats_until_stopped(home, make):
    actor = make()
    actor.do(on())
    await until(lambda: home.state("media_player.lounge") == "playing")
    home.set("media_player.lounge", "idle")  # The sound ended.
    await until(lambda: len(home.sent("media_player.play_media")) == 2)
    actor.do(SirenOff())
    await until(lambda: home.state("media_player.lounge") == "idle")
    count = len(home.sent("media_player.play_media"))
    await asyncio.sleep(0.5)
    assert len(home.sent("media_player.play_media")) == count


async def test_a_players_own_sound_is_used(home, make):
    chosen = {"id": "s", "ref": ref("media_player.lounge"), "volume": 50, "sound": "my-sound"}
    make(sirens=[chosen]).do(on())
    await until(lambda: home.sent("media_player.play_media"))
    assert home.sent("media_player.play_media")[0]["media_content_id"] == "my-sound"
    assert home.sent("media_player.volume_set")[0]["volume_level"] == 0.5


async def test_restart_with_sirens_on(home, make, hass_storage):
    """A new start turns off exactly what was saved, and waits for a siren that isn't back."""
    home.add("siren.hall", "on", supported_features=SIREN)
    home.add("switch.bell", "unavailable")
    home.set("media_player.lounge", "playing", volume_level=0.9)
    home.odd["switch.turn_off", "switch.bell"] = ignore
    hass_storage[STORE] = {
        "version": 1,
        "minor_version": 1,
        "key": STORE,
        "data": {"sirens": {"siren.hall": None, "switch.bell": None, "media_player.lounge": 0.2}},
    }
    actor = make()
    await actor.async_recover()
    await until(lambda: home.state("siren.hall") == "off")
    await until(lambda: home.state("media_player.lounge") == "idle")
    await until(
        lambda: home.hass.states.get("media_player.lounge").attributes["volume_level"] == 0.2
    )
    await until(lambda: "siren_off:switch.bell" in home.problems)
    home.add("switch.bell", "on")
    del home.odd["switch.turn_off", "switch.bell"]
    await until(lambda: saved(hass_storage) == {})
    assert home.state("switch.bell") == "off"
    assert not home.problems
    assert not [each for each in home.calls if each[1] == "siren.outside"]


async def test_a_real_restart_mid_siren(home, make, hass_storage):
    first = make()
    first.do(on())
    await until(lambda: home.state("siren.hall") == "on")
    for siren in first.sirens._all.values():
        siren.leave()  # Home Assistant is killed.
    second = make()
    await second.async_recover()
    await until(lambda: saved(hass_storage) == {})
    assert home.state("siren.hall") == home.state("switch.bell") == "off"


async def test_nothing_to_recover(home, make):
    actor = make()
    await actor.async_recover()
    actor.do(SirenOff())
    await asyncio.sleep(0.05)
    assert not home.calls


async def test_stopping_turns_sirens_off(home, make, hass_storage):
    actor = make()
    actor.do(on())
    await until(lambda: home.state("siren.hall") == "on")
    await actor.async_stop()
    assert home.state("siren.hall") == home.state("switch.bell") == "off"
    assert saved(hass_storage) == {}


async def test_a_siren_that_never_says_how_it_is(home, make, hass_storage):
    home.odd["siren.turn_on", "siren.hall"] = ignore
    home.odd["siren.turn_off", "siren.hall"] = ignore
    home.add("siren.hall", "unknown", supported_features=3)
    actor = make()
    actor.do(on())
    await until(lambda: home.sent("siren.turn_on"))
    actor.do(SirenOff())
    await until(lambda: saved(hass_storage) == {})
    assert not home.problems


async def test_a_missing_siren_is_reported_and_the_rest_sound(home, make):
    actor = make()
    actor.resolve = lambda link: None if "hall" in link["entity_id"] else link["entity_id"]
    actor.do(on())
    await until(lambda: home.state("switch.bell") == "on")
    assert "can’t be found" in "".join(home.problems.values())


async def test_the_sound_file_is_served_without_signing_in(hass, hass_client_no_auth):
    from homeassistant.setup import async_setup_component

    assert await async_setup_component(hass, "http", {})
    await act.async_setup_sounds(hass)
    client = await hass_client_no_auth()
    reply = await client.get("/house_lookout_sounds/siren.wav?v=1")
    assert reply.status == 200
    assert reply.content_type.startswith("audio/")


def test_the_sound_file_is_sound():
    with wave.open(str(act._SOUNDS / "siren.wav")) as sound:
        assert sound.getnframes() / sound.getframerate() == act._SOUND_SECONDS


# ---------- Lights ----------


async def test_lights_come_on_in_the_dark_and_go_back(home, make):
    actor = make()
    actor.do(LightOn("k1"))  # No sun at all counts as dark.
    await until(lambda: home.state("light.drive") == home.state("switch.porch") == "on")
    actor.do(LightRestore("k1"))
    await until(lambda: home.state("light.drive") == home.state("switch.porch") == "off")


async def test_lights_stay_off_in_daylight(home, make):
    home.add("sun.sun", "above_horizon")
    actor = make()
    actor.do(LightOn("k1"))
    actor.do(LightFlash("k1"))
    await asyncio.sleep(0.05)
    assert not home.calls


async def test_a_light_already_on_is_left_alone(home, make):
    home.set("light.drive", "on", brightness=90)
    actor = make()
    actor.do(LightOn("k1"))
    await until(lambda: home.state("switch.porch") == "on")
    actor.do(LightRestore("k1"))
    await until(lambda: home.state("switch.porch") == "off")
    assert not [each for each in home.calls if each[1] == "light.drive"]


async def test_flash_pulses_a_light_and_never_clicks_a_relay(home, make):
    home.set("light.drive", "on", brightness=90)
    home.add("light.relay", "off", supported_color_modes=["onoff"])
    actor = make()
    actor.settings["areas"][0]["lights"].append(ref("light.relay"))
    actor.do(LightOn("k1"))
    actor.do(LightFlash("k1"))
    await until(lambda: len(home.sent("light.turn_on", "light.drive")) == 11)
    assert len(home.sent("switch.turn_on")) == len(home.sent("light.turn_on", "light.relay")) == 1
    assert not home.sent("light.turn_off")
    actor.do(LightRestore("k1"))
    await until(lambda: home.sent("light.turn_on", "light.drive")[-1]["brightness"] == 90)
    await until(lambda: home.state("light.relay") == "off")
    assert home.state("light.drive") == "on"


async def test_a_light_somebody_touched_is_left_alone(home, make):
    actor = make()
    actor.do(LightOn("k1"))
    await until(lambda: home.state("light.drive") == home.state("switch.porch") == "on")
    # Alex turns on the porch, which is already on, and dims the drive.
    await home.hass.services.async_call("switch", "turn_on", {"entity_id": "switch.porch"}, True)
    home.hass.states.async_set("light.drive", "on", {"brightness": 40}, context=Context("alex"))
    home.calls.clear()
    actor.do(LightRestore("k1"))
    await asyncio.sleep(0.05)
    assert not home.calls


async def test_a_light_shared_by_two_areas_waits_for_both(home, make):
    actor = make()
    actor.settings["areas"][1]["lights"] = [ref("light.drive")]
    actor.do(LightOn("k1"))
    actor.do(LightOn("k2"))
    await until(lambda: home.state("light.drive") == "on")
    actor.do(LightRestore("k1"))
    await until(lambda: home.state("switch.porch") == "off")
    assert home.state("light.drive") == "on"
    actor.do(LightRestore("k2"))
    await until(lambda: home.state("light.drive") == "off")


async def test_a_light_that_hangs_holds_up_nothing(home, make):
    home.odd["light.turn_on", "light.drive"] = hang
    actor = make()
    actor.do(LightOn("k1"))
    actor.do(on())
    await until(lambda: home.state("switch.porch") == home.state("siren.hall") == "on", 0.15)
    await until(lambda: "light:light.drive" in home.problems)


# ---------- Speech ----------


def tell(key="lingering", **more):
    more = {"level": Level.LINGERING, "mode": Mode.NIGHT, "area": "k1", "speak": True, **more}
    return Tell(key, **more)


def speaks(home, seconds=0.05):
    async def speak(call):
        player = call.data["media_player_entity_id"]
        home.set(player, "playing")

        async def end():
            await asyncio.sleep(seconds)
            home.set(player, "idle")

        home.hass.async_create_background_task(end(), "end")

    home.odd["tts.speak", "tts.voice"] = speak


async def test_speaks_at_its_volume_and_puts_it_back(home, make):
    speaks(home)
    make().do(tell(params={"seconds": 30}))
    await until(lambda: len(home.sent("media_player.volume_set")) == 2)
    assert [each["volume_level"] for each in home.sent("media_player.volume_set")] == [0.4, 0.2]
    said = home.sent("tts.speak")[0]
    assert said["media_player_entity_id"] == "media_player.landing"
    assert said["message"] == ("Someone is on the driveway, and they've been there for 30 seconds.")
    assert [each[0] for each in home.calls] == [
        "media_player.volume_set",
        "tts.speak",
        "media_player.volume_set",
    ]


async def test_an_urgent_sentence_replaces_those_waiting(home, make):
    speaks(home, 0.2)
    actor = make()
    actor.do(tell())
    await until(lambda: home.sent("tts.speak"))
    actor.do(tell("left_open", params={"name": "Back door"}))
    actor.do(tell("still_there", urgent=True))
    actor.do(tell("one_sign", urgent=True, area="k2"))
    await until(lambda: len(home.sent("media_player.volume_set")) >= 3)
    await asyncio.sleep(0.3)
    said = [each["message"] for each in home.sent("tts.speak")]
    assert len(said) == 2
    assert "in the hall" in said[1]
    assert home.hass.states.get("media_player.landing").attributes["volume_level"] == 0.2


async def test_not_said_when_not_asked_or_when_off(home, make):
    actor = make()
    actor.do(tell(speak=False))
    actor.do(tell(mode=Mode.OFF))
    await asyncio.sleep(0.05)
    assert not home.calls


async def test_every_kind_of_speaker_and_a_broken_one(hass, home, make, monkeypatch):
    monkeypatch.setattr(act, "_SPEECH_LONGEST", 0.1)
    home.add("assist_satellite.hall", "idle")
    home.add("notify.kitchen", "unknown")
    home.odd["tts.speak", "tts.voice"] = fail
    speakers = [
        {"ref": ref(name), "volume": 40}
        for name in ("media_player.landing", "assist_satellite.hall", "notify.kitchen")
    ]
    make(night={"speakers": speakers}).do(tell())
    await until(lambda: "speaker:media_player.landing" in home.problems)
    await until(lambda: home.sent("assist_satellite.announce") and home.sent("notify.send_message"))
    assert "on the driveway" in home.sent("notify.send_message")[0]["message"]
    assert len(home.problems) == 1


async def test_a_siren_takes_over_a_speaker_and_the_first_volume_returns(home, make, hass_storage):
    speaks(home, 5)
    chosen = {"id": "s", "ref": ref("media_player.landing"), "volume": 100, "sound": None}
    actor = make(sirens=[chosen])
    actor.do(tell())
    await until(lambda: home.sent("tts.speak"))
    actor.do(on())
    actor.do(tell("break_in", urgent=True, level=Level.BREAK_IN))
    await until(lambda: home.sent("media_player.play_media"))
    actor.do(SirenOff())
    await until(lambda: saved(hass_storage) == {})
    assert len(home.sent("tts.speak")) == 1
    assert hass_volume(home) == 0.2


def hass_volume(home):
    return home.hass.states.get("media_player.landing").attributes["volume_level"]


async def test_own_wording(home, make):
    speaks(home)
    make(wording={"lingering": "Look at the {area}!"}).do(tell())
    await until(lambda: home.sent("tts.speak"))
    assert home.sent("tts.speak")[0]["message"] == "Look at the driveway!"


# ---------- The rest ----------


async def test_scripts_get_the_step_and_the_area(home, make):
    home.add("script.over", "off")
    actor = make(scripts={"over": ref("script.over")})
    actor.do(Step("over", "k1"))
    actor.do(Step("seen", "k1"))
    await until(lambda: home.calls)
    assert home.calls == [
        (
            "script.turn_on",
            "script.over",
            {
                "entity_id": "script.over",
                "variables": {"step": "over", "area": "k1", "area_name": "Driveway"},
            },
        )
    ]


async def test_tablet_screens_wake(home, make):
    tablets = [
        {"id": "t1", "name": "Hall tablet", "screen": ref("button.wake")},
        {"id": "t2", "name": "Landing tablet", "screen": ref("switch.porch")},
        {"id": "t3", "name": "Old tablet", "screen": None},
    ]
    make(tablets=tablets).do(tell("fault", speak=False, urgent=True))
    await until(lambda: home.sent("button.press") and home.sent("switch.turn_on"))


async def test_a_bad_setting_does_not_stop_the_next_action(home, make):
    actor = make(scripts=5)
    actor.do(Step("over", "k1"))
    assert "action:Step" in home.problems
    actor.do(on())
    await until(lambda: home.state("siren.hall") == "on")


AI = {"on": True, "ref": ref("ai_task.helper")}


async def test_ai_describes_a_picture(hass, home, make):
    asked = []

    async def reply(call):
        asked.append(call.data)
        return {"data": {"description": "A person\nis walking  past.", "next_door": "sure"}}

    answer(hass, reply)
    look = await make(ai=AI).async_look("k1", "camera.drive")
    assert look == act.Look("A person is walking past.", True)
    assert asked[0]["attachments"][0]["media_content_id"] == "media-source://camera/camera.drive"


@pytest.mark.parametrize(
    "reply", [None, {}, {"data": None}, {"data": {"description": "x", "next_door": "yes"}}]
)
async def test_ai_trouble_is_never_sure(hass, home, make, reply):
    async def answered(call):
        return reply

    answer(hass, answered)
    assert not (await make(ai=AI).async_look("k1", "camera.drive")).next_door


@pytest.mark.parametrize("trouble", [hang, fail])
async def test_ai_that_hangs_or_fails(hass, home, make, trouble):
    answer(hass, trouble)
    assert await make(ai=AI).async_look("k1", "camera.drive") == act.Look()
    assert "ai" in home.problems


async def test_ai_not_asked_when_off(hass, home, make):
    asked = []
    answer(hass, asked.append)
    assert await make().async_look("k1", "camera.drive") == act.Look()
    assert not asked


# ---------- Tests from the setup page ----------


async def test_a_siren_test_is_short_and_quiet(home, make, hass_storage):
    actor = make()
    assert await actor.async_test_siren("s1") == [
        {"name": "hall", "ok": True, "text": "It sounded quietly for about a second."}
    ]
    assert home.sent("siren.turn_on")[0] == {
        "entity_id": "siren.hall",
        "volume_level": 0.1,
        "duration": 1,
    }
    assert home.state("siren.hall") == "off"
    (bell,) = await actor.async_test_siren(actor.settings["sirens"][1])
    assert bell["ok"] and "can’t be made quiet" in bell["text"]
    assert not (await actor.async_test_siren("nothing"))[0]["ok"]
    await until(lambda: saved(hass_storage) == {})


@pytest.mark.parametrize("trouble", [hang, fail, ignore])
async def test_a_siren_test_that_fails(home, make, trouble):
    home.odd["siren.turn_on", "siren.hall"] = trouble
    (result,) = await make().async_test_siren("s1")
    assert not result["ok"]


async def test_a_real_break_in_during_a_test_is_loud(home, make):
    actor = make()
    test = asyncio.create_task(actor.async_test_siren("s3"))
    await until(lambda: home.state("media_player.lounge") == "playing")
    actor.do(on())
    await until(
        lambda: home.hass.states.get("media_player.lounge").attributes["volume_level"] == 0.9
    )
    await test
    assert home.state("media_player.lounge") == "playing"
    assert not (await actor.async_test_siren("s3"))[0]["ok"]
    assert home.state("media_player.lounge") == "playing"


async def test_everything_is_tested_but_the_outside_siren(home, make):
    speaks(home)
    home.add("sun.sun", "above_horizon")
    results = await make().async_test_all()
    assert all(each["ok"] for each in results), results
    assert [each["name"] for each in results] == [
        "hall",
        "bell",
        "lounge",
        "landing",
        "drive",
        "porch",
        "outside",
    ]
    assert "Left out" in results[-1]["text"]
    assert not [each for each in home.calls if each[1] == "siren.outside"]
    await until(lambda: home.state("light.drive") == home.state("switch.porch") == "off")


async def test_a_speaker_test(home, make):
    speaks(home)
    actor = make()
    (result,) = await actor.async_test_speaker("media_player.landing")
    assert result == {"name": "landing", "ok": True, "text": "It spoke quietly."}
    assert home.sent("media_player.volume_set")[0]["volume_level"] == 0.2
    home.odd["tts.speak", "tts.voice"] = fail
    assert not (await actor.async_test_speaker("media_player.landing"))[0]["ok"]
