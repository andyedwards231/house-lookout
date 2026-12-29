"""A pretend home for the tests of act.py and notify.py.

Not a conftest.py, so it doesn't get in the way of other tests: import what is needed.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from types import SimpleNamespace
from typing import Any

import pytest
from homeassistant.core import HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.house_lookout import act

SIREN = 1 | 2 | 8 | 16  # On, off, volume, duration.
PLAYER = 1 | 4 | 512 | 4096  # Pause, volume, play media, stop.


def ref(entity_id: str) -> dict[str, Any]:
    """Link to an entity."""
    return {"id": None, "entity_id": entity_id}


def settings(**changes: Any) -> dict[str, Any]:
    """Settings for an invented home."""
    speakers = [{"ref": ref("media_player.landing"), "volume": 40}]
    return {
        "areas": [
            {
                "id": "k1",
                "name": "Driveway",
                "kind": "front",
                "lights": [ref("light.drive"), ref("switch.porch")],
                "cameras": [ref("camera.drive")],
                "hand_siren": True,
                "sirens": [{"id": "o1", "ref": ref("siren.outside"), "volume": 100}],
            },
            {"id": "k2", "name": "Hall", "kind": "inside"},
        ],
        "sirens": [
            {"id": "s1", "ref": ref("siren.hall"), "volume": 80, "sound": None},
            {"id": "s2", "ref": ref("switch.bell"), "volume": 100, "sound": None},
            {"id": "s3", "ref": ref("media_player.lounge"), "volume": 90, "sound": None},
        ],
        "siren_minutes": 3,
        "night": {"phones": [], "speakers": speakers},
        "away": {"phones": [], "speakers": speakers},
        "backup": [],
        "voice": ref("tts.voice"),
        "tablets": [],
        "ai": {"on": False, "ref": None},
        "wording": {},
        "scripts": {},
        **changes,
    }


class Home:
    """Pretend devices that do as they're told, unless told otherwise."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.odd: dict[tuple[str, str], Callable[[ServiceCall], Awaitable[Any]]] = {}
        self.problems: dict[str, str] = {}
        self.said: list[str] = []
        self.add("siren.hall", "off", supported_features=SIREN)
        self.add("siren.outside", "off", supported_features=SIREN)
        self.add("switch.bell", "off")
        self.add("switch.porch", "off")
        for name in ("media_player.lounge", "media_player.landing"):
            self.add(name, "idle", supported_features=PLAYER, volume_level=0.2)
        self.add("light.drive", "off", supported_color_modes=["brightness"])
        self.add("tts.voice", "unknown")
        for service in (
            "siren.turn_on siren.turn_off switch.turn_on switch.turn_off light.turn_on "
            "light.turn_off media_player.play_media media_player.media_stop "
            "media_player.media_pause media_player.volume_set tts.speak notify.send_message "
            "assist_satellite.announce button.press script.turn_on"
        ).split():
            domain, name = service.split(".")
            hass.services.async_register(domain, name, self._handle)

    def add(self, entity_id: str, state: str, **attributes: Any) -> None:
        self.hass.states.async_set(entity_id, state, attributes)

    def state(self, entity_id: str) -> str:
        return self.hass.states.get(entity_id).state

    def set(self, entity_id: str, state: str, call: ServiceCall | None = None, **more: Any) -> None:
        old = self.hass.states.get(entity_id)
        self.hass.states.async_set(
            entity_id, state, {**old.attributes, **more}, context=call.context if call else None
        )

    async def _handle(self, call: ServiceCall) -> None:
        service = f"{call.domain}.{call.service}"
        entity_id = call.data["entity_id"]
        self.calls.append((service, entity_id, dict(call.data)))
        if odd := self.odd.get((service, entity_id)):
            await odd(call)
        else:
            self.obey(call)

    def obey(self, call: ServiceCall) -> None:
        entity_id = call.data["entity_id"]
        match call.service:
            case "turn_on" | "turn_off" if call.domain != "script":
                bright = (
                    {"brightness": call.data["brightness"]} if "brightness" in call.data else {}
                )
                self.set(entity_id, call.service.removeprefix("turn_"), call, **bright)
            case "play_media":
                self.set(entity_id, "playing", call)
            case "media_stop" | "media_pause":
                self.set(entity_id, "idle", call)
            case "volume_set":
                state = self.state(entity_id)
                self.set(entity_id, state, call, volume_level=call.data["volume_level"])

    def sent(self, service: str, entity_id: str | None = None) -> list[dict[str, Any]]:
        return [
            data
            for name, entity, data in self.calls
            if name == service and entity_id in (None, entity)
        ]

    def problem(self, key: str, text: str | None) -> None:
        self.said.append(key)
        if text is None:
            self.problems.pop(key, None)
        else:
            self.problems[key] = text


async def hang(call: ServiceCall) -> None:
    """Never answer."""
    await asyncio.sleep(1000)


async def fail(call: ServiceCall) -> None:
    """Refuse."""
    raise RuntimeError("Broken")


async def ignore(call: ServiceCall) -> None:
    """Accept and do nothing."""


async def until(check: Callable[[], Any], seconds: float = 3) -> None:
    """Wait for something to be true."""
    async with asyncio.timeout(seconds):
        while not check():
            await asyncio.sleep(0.005)


@pytest.fixture(scope="session")
def mock_bluetooth_adapters() -> None:
    """Take the place of the test kit's own, which needs a Bluetooth library we don't have."""


@pytest.fixture(name="quick")
def quick_fixture(monkeypatch: pytest.MonkeyPatch) -> None:
    """Make every wait in act.py about fifty times shorter."""
    for name, value in {
        "_CALL": 0.2,
        "_OFF_CALL": 0.1,
        "_VOLUME": 0.05,
        "_SAVE": 0.2,
        "_STARTING": 0.1,
        "_UNSURE": 0.6,
        "_OFF_EVERY": (0.02, 0.04, 0.06, 0.1),
        "_OFF_REPORT": 0.3,
        "_RECOVER_REPORT": 0.5,
        "_POLL": 0.005,
        "_SOUND_SECONDS": 0.3,
        "_FLASH_SECONDS": 0.02,
        "_LOOK": 0.2,
        "_TEST_SIREN": 0.2,
        "_TEST_LIGHT": 0.1,
    }.items():
        assert hasattr(act, name)
        monkeypatch.setattr(act, name, value)
    monkeypatch.setattr(act.call, "__defaults__", (0.2, None, False))
    monkeypatch.setattr(act.Siren.stop, "__defaults__", (0.3,))


@pytest.fixture(name="home")
def home_fixture(hass: HomeAssistant, enable_custom_integrations: None) -> Home:
    """Pretend devices."""
    hass.config.internal_url = "http://192.0.2.1:8123"
    return Home(hass)


@pytest.fixture(name="make")
async def make_fixture(hass: HomeAssistant, home: Home, quick: None):
    """Make an Actor, and stop it afterwards."""
    made: list[act.Actor] = []

    def build(**changes: Any) -> act.Actor:
        actor = act.Actor(hass, settings(**changes), lambda link: link["entity_id"], home.problem)
        made.append(actor)
        return actor

    yield build
    for actor in made:
        actor.speech.stop()
        actor.lights.stop()
        for siren in actor.sirens._all.values():
            siren.leave()


@pytest.fixture(name="phones")
def phones_fixture(hass: HomeAssistant) -> dict[str, Any]:
    """Two pretend phones: an iPhone and an Android one. Gives their device IDs."""
    service = SimpleNamespace(registered_targets={})
    hass.data["mobile_app"] = {"notify": service}
    sent: dict[str, list[dict[str, Any]]] = {}
    found: dict[str, Any] = {"sent": sent, "odd": {}}

    async def handle(call: ServiceCall) -> None:
        sent.setdefault(call.service, []).append(dict(call.data))
        if odd := found["odd"].get(call.service):
            await odd(call)

    for name, maker in (("sam", "Apple"), ("alex", "Pretend")):
        entry = MockConfigEntry(
            domain="mobile_app",
            title=name,
            data={"webhook_id": f"hook_{name}", "manufacturer": maker, "device_id": name},
        )
        entry.add_to_hass(hass)
        device = dr.async_get(hass).async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={("mobile_app", name)},
            name=f"{name.capitalize()}’s phone",
        )
        found[name] = device.id
        service.registered_targets[f"mobile_app_{name}"] = f"hook_{name}"
        hass.services.async_register("notify", f"mobile_app_{name}", handle)
    return found


def answer(hass: HomeAssistant, reply: Callable[[ServiceCall], Awaitable[Any]]) -> None:
    """Pretend to be the AI."""
    hass.services.async_register(
        "ai_task", "generate_data", reply, supports_response=SupportsResponse.ONLY
    )
