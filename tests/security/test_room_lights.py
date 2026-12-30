"""Which changes of a light the rules hear about, and which movement it can explain."""
# ruff: noqa: F401, F811 - fixtures are imported by name

import pytest
from homeassistant.core import Context
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component

from custom_components.house_lookout.engine.types import LightsChanged, Seen
from custom_components.house_lookout.settings import setup_checks, upgrade_settings
from custom_components.house_lookout.watch import Watch
from tests.security.conftest_c import area, home, mock_bluetooth_adapters, settings

LAMP = "light.kitchen"
RELAY = "switch.kitchen"


@pytest.fixture
async def kitchen(home):
    """A kitchen with a camera, another sensor and two lights, one of them a switch."""
    home.events = []
    home.chosen = settings(
        areas=[
            area(
                "inside",
                "Kitchen",
                people=[home.add("binary_sensor.person", device="Camera")],
                movement=[
                    home.add("binary_sensor.motion", device="Camera"),
                    home.add("binary_sensor.pir", device="Sensor"),
                ],
                room_lights=[home.add(LAMP, "on", brightness=200), home.add(RELAY, "on")],
            )
        ]
    )
    home.add("camera.kitchen", "idle", device="Camera")

    async def switch(call):
        """Lights keep the context of whoever asked."""
        home.hass.states.async_set(
            call.data["entity_id"], call.data["to"], call.data.get("with"), context=call.context
        )

    home.hass.services.async_register("light", "turn", switch)
    home.watch = Watch(home.hass, home.chosen, home.events.append)
    home.watch.start()
    home.events.clear()
    yield home
    home.watch.stop()


async def ask(home, entity_id, to, context=None, **attributes):
    data = {"entity_id": entity_id, "to": to, "with": attributes}
    await home.hass.services.async_call("light", "turn", data, blocking=True, context=context)
    await home.hass.async_block_till_done()


def lights(home):
    return [event for event in home.events if isinstance(event, LightsChanged)]


@pytest.mark.parametrize("entity_id", [LAMP, RELAY])
@pytest.mark.parametrize(
    "context",
    [Context(), Context(parent_id="a trigger"), Context(user_id="someone in the app")],
    ids=["at a time", "after a trigger", "by a person"],
)
async def test_home_assistant_switches_a_light(kitchen, entity_id, context):
    await ask(kitchen, entity_id, "off", context)
    assert kitchen.events == [LightsChanged("kitchen")]


async def test_a_light_switched_at_the_wall_explains_nothing(kitchen):
    kitchen.say(LAMP, "off")
    kitchen.say(RELAY, "off")
    await kitchen.hass.async_block_till_done()
    assert not kitchen.events


async def test_at_the_wall_just_after_home_assistant_did_something_else(kitchen):
    await ask(kitchen, "light.elsewhere", "off")
    kitchen.say(LAMP, "off")
    await kitchen.hass.async_block_till_done()
    assert not kitchen.events


async def test_dimming_counts_and_saying_the_same_again_doesnt(kitchen):
    await ask(kitchen, LAMP, "on", brightness=200)
    await ask(kitchen, LAMP, "on", brightness=200, color_temp_kelvin=3000)
    assert not lights(kitchen)
    await ask(kitchen, LAMP, "on", brightness=20)
    assert len(lights(kitchen)) == 1


async def test_a_light_that_only_comes_back(kitchen):
    kitchen.say(LAMP, "unavailable")
    kitchen.say(LAMP, "on", brightness=200)
    await kitchen.hass.async_block_till_done()
    assert not kitchen.events


async def test_an_order_from_long_ago(kitchen):
    context = Context()
    await ask(kitchen, "light.elsewhere", "off", context)
    await kitchen.wait(11)
    kitchen.hass.states.async_set(LAMP, "off", context=context)
    await kitchen.hass.async_block_till_done()
    assert not lights(kitchen)


async def test_a_long_script_that_uses_one_context(kitchen):
    context = Context()
    for _ in range(3):
        await ask(kitchen, "light.elsewhere", "off", context)
        await kitchen.wait(8)
    await ask(kitchen, LAMP, "off", context)
    assert len(lights(kitchen)) == 1
    assert len(kitchen.watch._room_lights._orders) == 1


async def test_a_renamed_light(kitchen):
    await kitchen.rename(LAMP, "light.worktop")
    kitchen.events.clear()
    await ask(kitchen, "light.worktop", "off")
    assert lights(kitchen) == [LightsChanged("kitchen")]


async def test_nothing_is_followed_when_no_lights_were_chosen(home):
    chosen = settings(areas=[area("inside", "Hall", movement=[home.add("binary_sensor.hall")])])
    before = home.hass.bus.async_listeners().get("call_service", 0)
    watch = Watch(home.hass, chosen, lambda event: None)
    watch.start()
    assert home.hass.bus.async_listeners().get("call_service", 0) == before
    watch.stop()


async def test_listening_ends(kitchen):
    kitchen.watch.stop()
    await ask(kitchen, LAMP, "off")
    assert not kitchen.events


async def test_only_a_cameras_own_movement_can_be_light(kitchen):
    device = er.async_get(kitchen.hass).async_get("binary_sensor.motion").device_id
    pir = er.async_get(kitchen.hass).async_get("binary_sensor.pir").device_id
    kitchen.say("binary_sensor.motion", "on")
    kitchen.say("binary_sensor.person", "on")
    kitchen.say("binary_sensor.person", "off")
    kitchen.say("binary_sensor.motion", "off")
    kitchen.say("binary_sensor.pir", "on")
    assert kitchen.events == [
        Seen("kitchen", device, True, picture=True),
        Seen("kitchen", device, True, person=True),
        Seen("kitchen", device, False),
        Seen("kitchen", pir, True),
    ]


async def test_said_again_it_is_still_only_a_picture(kitchen):
    kitchen.say("binary_sensor.motion", "on")
    kitchen.events.clear()
    kitchen.watch.again()
    assert [event.picture for event in kitchen.events] == [True]


def problems(home, chosen):
    return [
        each["text"]
        for each in setup_checks(home.hass, chosen)
        if not each["ok"] and each.get("field") == "room_lights"
    ]


async def test_setup_says_when_the_lights_make_no_difference(kitchen):
    assert not problems(kitchen, kitchen.chosen)
    kitchen.chosen["areas"][0]["movement"].pop(0)
    [text] = problems(kitchen, kitchen.chosen)
    assert "belongs to a camera" in text


def test_older_settings_have_no_such_lights():
    old = settings(areas=[area("inside", "Hall")])
    del old["areas"][0]["room_lights"]
    assert upgrade_settings(old)["areas"][0]["room_lights"] == []


@pytest.mark.parametrize(
    "trigger",
    [
        {"trigger": "time", "at": "21:00:00"},
        {"trigger": "state", "entity_id": "input_boolean.night"},
    ],
    ids=["at a time", "after something else"],
)
async def test_a_real_automation_and_a_real_light(home, trigger):
    """Nothing pretended between the automation and the light, so the contexts are real."""
    hass = home.hass
    await hass.config.async_set_time_zone("UTC")
    lamp = {
        "name": "Lamp",
        "turn_on": [],
        "turn_off": [],
    }
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "input_boolean", {"input_boolean": {"night": None}})
    assert await async_setup_component(hass, "template", {"template": [{"light": [lamp]}]})
    action = {"action": "homeassistant.turn_off", "target": {"entity_id": "light.lamp"}}
    bedtime = {"alias": "Bedtime", "triggers": [trigger], "actions": [action]}
    assert await async_setup_component(hass, "automation", {"automation": [bedtime]})
    await hass.async_block_till_done()
    await hass.services.async_call("light", "turn_on", {"entity_id": "light.lamp"}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get("light.lamp").state == "on"

    lamp_ref = {"id": None, "entity_id": "light.lamp"}
    movement = [home.add("binary_sensor.motion", device="Camera")]
    chosen = settings(areas=[area("inside", "Hall", movement=movement, room_lights=[lamp_ref])])
    events = []
    watch = Watch(hass, chosen, events.append)
    watch.start()
    events.clear()
    if trigger["trigger"] == "time":
        await home.wait(5400)
    else:
        call = {"entity_id": "input_boolean.night"}
        await hass.services.async_call("input_boolean", "turn_on", call, blocking=True)
        await hass.async_block_till_done()
    watch.stop()
    call = {"entity_id": "automation.bedtime"}
    await hass.services.async_call("automation", "turn_off", call, blocking=True)
    assert hass.states.get("light.lamp").state == "off"
    assert events == [LightsChanged("hall")]
