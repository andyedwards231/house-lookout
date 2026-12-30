"""Invented homes with pretend devices, for the whole of House Lookout at once."""

from __future__ import annotations

import asyncio
import copy
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER
from homeassistant.auth.models import Credentials
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import (
    CLIENT_ID,
    MockConfigEntry,
    MockUser,
    async_fire_time_changed,
)

from custom_components.house_lookout.const import DOMAIN
from custom_components.house_lookout.lookout import LOOKOUT

START = "2030-01-10 21:00:00+00:00"
CODE = "2468"
SIREN = 1 | 2 | 8 | 16
PLAYER = 1 | 4 | 512 | 4096
SERVICES = (
    "siren.turn_on siren.turn_off switch.turn_on switch.turn_off light.turn_on light.turn_off "
    "media_player.play_media media_player.media_stop media_player.media_pause "
    "media_player.volume_set tts.speak script.turn_on"
)


class Home:
    """Pretend devices, accounts and time."""

    def __init__(self, hass, freezer, storage, sockets) -> None:
        self.hass: HomeAssistant = hass
        self.freezer: FrozenDateTimeFactory = freezer
        self.storage = storage
        self.sockets = sockets
        self.calls: list[tuple[str, str]] = []
        self.sent: list[dict[str, Any]] = []
        self.settings: dict[str, Any] = {}
        self.devices = MockConfigEntry(domain="pretend")
        self.devices.add_to_hass(hass)
        self.entry = MockConfigEntry(domain=DOMAIN, title="Lookout", data={})
        self.users: dict[str, MockUser] = {}
        self.clients: dict[str, Any] = {}
        for service in SERVICES.split():
            hass.services.async_register(*service.split("."), self._obey)

    # ---------- Devices ----------

    async def _obey(self, call: ServiceCall) -> None:
        entity_id = call.data["entity_id"]
        self.calls.append((f"{call.domain}.{call.service}", entity_id))
        old = self.hass.states.get(entity_id)
        match call.service:
            case "turn_on" | "turn_off" if call.domain != "script":
                self.say(entity_id, call.service[5:], **old.attributes)
            case "play_media":
                self.say(entity_id, "playing", **old.attributes)
            case "media_stop" | "media_pause":
                self.say(entity_id, "idle", **old.attributes)

    def called(self, service: str, entity_id: str | None = None) -> int:
        return sum(name == service and entity_id in (None, each) for name, each in self.calls)

    def ref(self, entity_id: str, state: str = "off", **attributes: Any) -> dict[str, Any]:
        """Add a device with one entity, and return a link to it."""
        domain, name = entity_id.split(".")
        title = name.replace("_", " ").capitalize()
        device = dr.async_get(self.hass).async_get_or_create(
            config_entry_id=self.devices.entry_id, identifiers={("pretend", name)}, name=title
        )
        entry = er.async_get(self.hass).async_get_or_create(
            domain,
            "pretend",
            name,
            suggested_object_id=name,
            config_entry=self.devices,
            device_id=device.id,
            original_name=title,
        )
        self.say(entity_id, state, friendly_name=title, **attributes)
        return {"id": entry.id, "entity_id": entity_id}

    def say(self, entity_id: str, state: str, **attributes: Any) -> None:
        old = self.hass.states.get(entity_id)
        attributes = attributes or (dict(old.attributes) if old else {})
        self.hass.states.async_set(entity_id, state, attributes)

    def on(self, name: str) -> None:
        self.say(f"binary_sensor.{name}", "on")

    def off(self, name: str) -> None:
        self.say(f"binary_sensor.{name}", "off")

    async def blip(self, name: str, seconds: float = 3) -> None:
        self.on(name)
        await self.wait(seconds)
        self.off(name)
        await self.settle()

    def phone(self, name: str) -> str:
        """Add a phone with the app, and return its device ID."""
        entry = MockConfigEntry(
            domain="mobile_app", data={"webhook_id": f"hook_{name}", "manufacturer": "Apple"}
        )
        entry.add_to_hass(self.hass)
        device = dr.async_get(self.hass).async_get_or_create(
            config_entry_id=entry.entry_id,
            identifiers={("mobile_app", name)},
            name=f"{name.capitalize()}’s phone",
        )
        service = self.hass.data.setdefault("mobile_app", {}).setdefault(
            "notify", SimpleNamespace(registered_targets={})
        )
        service.registered_targets[f"mobile_app_{name}"] = f"hook_{name}"

        async def handle(call: ServiceCall) -> None:
            self.sent.append(dict(call.data))

        self.hass.services.async_register("notify", f"mobile_app_{name}", handle)
        return device.id

    @property
    def titles(self) -> list[str]:
        return [each["title"] for each in self.sent if "title" in each]

    # ---------- Time ----------

    async def turn(self) -> None:
        """Let files and everything else get on. A job that ends at once wouldn't by itself."""
        await self.hass.async_add_executor_job(lambda: None)
        await asyncio.sleep(0)

    async def settle(self) -> None:
        await self.hass.async_block_till_done(wait_background_tasks=False)
        for _ in range(12):  # Files are written, and actions wait for that.
            await self.turn()
            await self.hass.async_block_till_done(wait_background_tasks=False)

    async def wait(self, seconds: float, step: float = 5) -> None:
        self.clients.clear()  # Jumps in time end connections that a real browser would keep.
        while seconds > 0:
            self.freezer.tick(min(seconds, step))
            async_fire_time_changed(self.hass)
            await self.settle()
            seconds -= step

    # ---------- Lookout ----------

    @property
    def lookout(self):
        return self.hass.data[LOOKOUT]

    @property
    def level(self) -> str:
        return self.lookout.view()["level"]

    @property
    def mode(self) -> str:
        return self.lookout.view()["mode"]

    async def start(self, code: bool = True, **changes: Any) -> None:
        """Start with settings that were saved earlier."""
        self.settings |= changes
        saved = {"revision": 1, "settings": {"finished": True, **self.settings}}
        self.storage[f"{DOMAIN}.security"] = {
            "version": 1,
            "minor_version": 1,
            "key": f"{DOMAIN}.security",
            "data": copy.deepcopy(saved),
        }
        self.entry.add_to_hass(self.hass)
        assert await self.hass.config_entries.async_setup(self.entry.entry_id)
        await self.settle()
        if code and not self.lookout.code.is_set:
            await self.lookout.code.async_set(CODE)
            self.lookout.async_show()

    async def unload(self) -> None:
        """Unload. Stopping sirens takes a moment, so time goes on meanwhile."""
        assert await self.during(self.hass.config_entries.async_unload(self.entry.entry_id))
        self.clients.clear()

    async def during(self, work: Any) -> Any:
        """Let time go on until something is done."""
        done = asyncio.ensure_future(work)
        while True:
            for _ in range(5):
                await self.turn()
            if done.done():
                return await done
            self.freezer.tick(0.2)
            async_fire_time_changed(self.hass)

    async def restart(self, crash: bool = True, sounding: str | None = None) -> None:
        """Stop and start again. After a crash, only what was on disk by then is there."""
        disk = copy.deepcopy(self.storage)
        await self.unload()
        await self.settle()
        if crash:
            self.storage.clear()
            self.storage.update(disk)
        if sounding:
            self.say(sounding, "on")
        self.calls.clear()
        assert await self.hass.config_entries.async_setup(self.entry.entry_id)
        await self.settle()

    async def history(self, who: str = "sam") -> list[dict[str, Any]]:
        now = self.lookout.now()
        answer = await self.ask(who, "security/history", **{"from": now - 86400, "to": now + 60})
        return answer["result"]["events"]

    # ---------- Accounts ----------

    async def user(self, name: str, admin: bool = False) -> MockUser:
        group = await self.hass.auth.async_get_group(GROUP_ID_ADMIN if admin else GROUP_ID_USER)
        user = MockUser(name=name.capitalize(), groups=[group]).add_to_hass(self.hass)
        user.credentials.append(
            Credentials(
                id=name,
                auth_provider_type="homeassistant",
                auth_provider_id=None,
                data={"username": name},
                is_new=False,
            )
        )
        self.users[name] = user
        return user

    async def token(self, who: str) -> str:
        user = self.users[who]
        token = await self.hass.auth.async_create_refresh_token(
            user, CLIENT_ID, credential=user.credentials[0]
        )
        return self.hass.auth.async_create_access_token(token)

    async def client(self, who: str) -> Any:
        if who not in self.clients:
            self.clients[who] = await self.sockets(self.hass, await self.token(who))
        return self.clients[who]

    async def ask(self, who: str, command: str, **fields: Any) -> dict[str, Any]:
        client = await self.client(who)
        await client.send_json_auto_id({"type": f"{DOMAIN}/{command}", **fields})
        answer = client.receive_json()
        return await (self.during(answer) if command == "setup/test" else answer)

    async def ok(self, who: str, command: str, **fields: Any) -> Any:
        answer = await self.ask(who, command, **fields)
        assert answer["success"], answer
        await self.settle()
        return answer["result"]

    async def refused(self, who: str, command: str, **fields: Any) -> str:
        answer = await self.ask(who, command, **fields)
        assert not answer["success"], answer
        return answer["error"]["code"]


@pytest.fixture
def camera():
    """Every pretend camera gives the same picture."""

    async def get(hass, entity_id, timeout):
        return SimpleNamespace(content_type="image/jpeg", content=f"from {entity_id}".encode())

    pretend = SimpleNamespace(async_get_image=get)
    with patch.dict("sys.modules", {"homeassistant.components.camera": pretend}):
        yield


@pytest.fixture
async def empty(hass, freezer, hass_storage, hass_ws_client, camera, tmp_path):
    """A home with accounts and nothing else. Sam looks after it, and Alex lives there."""
    freezer.move_to(START)
    hass.config.internal_url = "http://192.0.2.1:8123"
    with patch.object(hass.config, "config_dir", str(tmp_path)):
        assert await async_setup_component(hass, "http", {})
        home = Home(hass, freezer, hass_storage, hass_ws_client)
        await home.user("sam", admin=True)
        await home.user("alex")
        await home.user("tablet", admin=True)
        yield home
        if LOOKOUT in hass.data:
            await home.unload()
        await home.settle()
        await hass.async_block_till_done()


@pytest.fixture
def home(empty):
    """A house with an upstairs, a drive, two doors, a car, sirens and a wall tablet."""
    ref = empty.ref
    empty.hass.states.async_set("sun.sun", "below_horizon")
    speakers = [
        {"ref": ref("media_player.landing", "idle", supported_features=PLAYER, volume_level=0.3)}
    ]
    phone = empty.phone("sam")
    empty.settings = {
        "areas": [
            {
                "id": "drive",
                "name": "Driveway",
                "kind": "front",
                "people": [ref("binary_sensor.drive_person")],
                "cameras": [ref("camera.drive", "idle"), ref("camera.gate", "idle")],
                "lights": [ref("light.drive", supported_color_modes=["brightness"])],
                "hand_siren": True,
                "sirens": [
                    {"id": "o1", "ref": ref("siren.outside", supported_features=SIREN)},
                ],
            },
            {
                "id": "front",
                "name": "Front door",
                "kind": "way_in",
                "opens": [ref("binary_sensor.front_contact")],
            },
            {
                "id": "back",
                "name": "Back of the house",
                "kind": "way_in",
                "opens": [ref("binary_sensor.back_door"), ref("binary_sensor.larder_window")],
            },
            {
                "id": "car",
                "name": "Sam’s car",
                "kind": "car",
                "opens": [ref("binary_sensor.car_boot"), ref("lock.car", "locked")],
                "location": [ref("device_tracker.car", "home")],
            },
            {
                "id": "hall",
                "name": "Hall",
                "kind": "inside",
                "movement": [ref("binary_sensor.hall")],
                "cameras": [ref("camera.hall", "idle")],
            },
            {
                "id": "kitchen",
                "name": "Kitchen",
                "kind": "inside",
                "movement": [ref("binary_sensor.kitchen")],
            },
        ],
        "sirens": [
            {"id": "s1", "ref": ref("siren.hall", supported_features=SIREN), "volume": 90},
            {"id": "s2", "ref": ref("switch.bell")},
        ],
        "night": {"phones": [phone], "speakers": speakers},
        "away": {"phones": [phone], "speakers": speakers},
        "voice": ref("tts.voice", "unknown"),
        "people": [
            {"id": "p1", "name": "Sam", "refs": [ref("device_tracker.sam", "home")]},
            {"id": "p2", "name": "Alex", "refs": [ref("device_tracker.alex", "home")]},
        ],
        "upstairs": [ref("binary_sensor.landing")],
        "practice": {"on": False},
        "tablets": [
            {
                "id": "t1",
                "name": "Hall tablet",
                "user_id": empty.users["tablet"].id,
                "screen": ref("switch.tablet_screen"),
                "battery": ref("sensor.tablet_battery", "80"),
            }
        ],
    }
    return empty
