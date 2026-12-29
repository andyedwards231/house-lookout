"""Events and pictures."""
# ruff: noqa: F401, F811 - fixtures are imported by name

import asyncio
import json
from types import SimpleNamespace
from unittest.mock import patch

import pytest
from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE
from homeassistant.core import CoreState
from homeassistant.exceptions import HomeAssistantError

from custom_components.house_lookout import history as module
from custom_components.house_lookout.history import History, async_forget_history
from tests.security.conftest_c import home, mock_bluetooth_adapters, real_files

KEY = "house_lookout.history"
DAY = 86400


@pytest.fixture
def camera():
    """Answers for every pretend camera. The real one needs a library the test kit lacks."""

    def image(content_type, content):
        return SimpleNamespace(content_type=content_type, content=content)

    async def get(hass, entity_id, timeout):
        if entity_id == "camera.slow":
            await asyncio.sleep(60)
        if entity_id == "camera.broken":
            raise HomeAssistantError("http://user:secret@camera/")
        if entity_id == "camera.odd":
            raise ZeroDivisionError
        if entity_id == "camera.empty":
            return image("image/jpeg", b"")
        return image("image/png" if entity_id == "camera.png" else "image/jpeg", b"picture")

    pretend = SimpleNamespace(async_get_image=get)
    with patch.dict("sys.modules", {"homeassistant.components.camera": pretend}):
        yield


@pytest.fixture
async def history(hass, home, real_files):
    history = History(hass, 14)
    await history.async_start()
    yield history
    await history.async_stop()


def saved(folder):
    path = folder / KEY
    return json.loads(path.read_text())["data"]["events"] if path.exists() else None


async def test_add_close_and_why(history, home):
    first = history.add(at=100, key="seen", text="Someone is on the drive.", area="drive")
    history.add_why(first, 105, "The camera saw a person.")
    history.close(first, 160, "Someone was on the drive for 1 minute.")
    history.close("nothing", 1)
    history.add_why("nothing", 1, "x")
    assert history.query(0, 1000) == [
        {
            "id": first,
            "at": 100,
            "end": 160,
            "key": "seen",
            "level": "quiet",
            "area": "drive",
            "text": "Someone was on the drive for 1 minute.",
            "why": [{"at": 105, "text": "The camera saw a person."}],
            "practice": False,
            "incident": None,
            "pictures": [],
        }
    ]


async def test_query_by_time(history):
    for at, end in ((10, None), (50, 90), (30, None)):
        history.add(at=at, key=str(at), text="x", end=end)

    def found(start, end):
        return [event["key"] for event in history.query(start, end)]

    assert found(0, 100) == ["10", "30", "50"]
    assert found(30, 40) == ["30"]
    assert found(80, 100) == ["50"]
    assert found(91, 100) == []


async def test_saves_within_a_minute_and_never_puts_it_off(history, home, real_files):
    history.add(at=home.now, key="a", text="x")
    await home.wait(45)
    assert saved(real_files) is None
    for _ in range(3):
        history.add(at=home.now, key="b", text="x")
        await home.wait(5)
    await home.wait(5)
    assert len(saved(real_files)) == 4


async def test_a_busy_night_writes_little(history, home):
    real = history._store._async_write_data
    with patch.object(history._store, "_async_write_data", side_effect=real) as write:
        for _ in range(120):
            history.add(at=home.now, key="a", text="x")
            await home.wait(5)
    assert 5 <= write.await_count <= 10


async def test_something_serious_is_saved_sooner(history, home, real_files):
    history.add(at=home.now, key="a", text="x")
    history.add(at=home.now, key="b", text="x", level="break_in")
    await home.wait(7)
    assert len(saved(real_files)) == 2


async def test_nothing_lost_on_a_clean_stop(hass, home, real_files, camera):
    history = History(hass, 14)
    await history.async_start()
    event = history.add(at=home.now, key="a", text="x")
    task = history.snapshot(event, "camera.drive")
    await history.async_stop()
    again = History(hass, 14)
    await again.async_start()
    assert again.query(0, home.now)[0]["pictures"] == [task.result()]
    await again.async_stop()


async def test_nothing_lost_when_home_assistant_stops(hass, history, home, real_files):
    history.add(at=home.now, key="a", text="x")
    hass.set_state(CoreState.stopping)
    history.add(at=home.now, key="b", text="x")
    hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
    await hass.async_block_till_done()
    assert len(saved(real_files)) == 2
    hass.set_state(CoreState.running)


async def test_pictures(history, home, camera):
    event = history.add(at=home.now, key="a", text="x")
    first = await history.async_picture(event, "camera.drive")
    second = await history.snapshot(event, "camera.png")
    assert history.query(0, home.now)[0]["pictures"] == [first, second]
    assert history.picture_path(first).read_bytes() == b"picture"
    assert history.picture_path(first).suffix == ".jpg"
    assert history.picture_path(second).suffix == ".png"
    assert history.picture_path("../../secrets") is None
    assert not list(history.picture_path(first).parent.glob("*.part"))


async def test_a_camera_that_fails_is_only_logged_once_without_secrets(
    history, home, camera, caplog
):
    event = history.add(at=home.now, key="a", text="x")
    for name in ("broken", "broken", "odd", "empty"):
        assert await history.async_picture(event, f"camera.{name}") is None
    slow = history.snapshot(event, "camera.slow")
    await home.wait(15)
    assert slow.done() and slow.result() is None
    assert caplog.text.count("No picture from camera.broken") == 1
    assert "user:" not in caplog.text
    assert history.query(0, home.now)[0]["pictures"] == []


async def test_a_full_disk_loses_only_the_picture(history, home, camera):
    event = history.add(at=home.now, key="a", text="x")
    with patch.object(module, "_write", side_effect=OSError("No space left")):
        assert await history.async_picture(event, "camera.drive") is None
    assert len(history.query(0, home.now)) == 1


async def test_old_events_and_pictures_go(hass, home, real_files, camera):
    history = History(hass, 2)
    await history.async_start()
    old = history.add(at=home.now, key="old", text="x")
    picture = await history.async_picture(old, "camera.drive")
    path = history.picture_path(picture)
    home.freezer.tick(DAY)
    history.add(at=home.now, key="new", text="x")
    home.freezer.tick(DAY - 60)
    await home.wait(3700)
    assert [event["key"] for event in history.query(0, home.now)] == ["new"]
    assert history.picture_path(picture) is None and not path.exists()
    await history.async_stop()


async def test_oldest_pictures_go_when_there_is_no_room(history, home, camera):
    event = history.add(at=home.now, key="a", text="x")
    with patch.object(module, "_MOST_BYTES", 15):  # Two pictures.
        ids = []
        for _ in range(3):
            ids.append(await history.async_picture(event, "camera.drive"))
            home.freezer.tick(10)
    assert history.query(0, home.now)[0]["pictures"] == ids[1:]
    assert len(list(history.picture_path(ids[1]).parent.iterdir())) == 2


async def test_a_damaged_file_starts_again(hass, home, real_files):
    for content in ("{ no", '{"version": 1, "data": {"events": [1, {"id": "x"}]}}'):
        (real_files / KEY).write_text(content)
        history = History(hass, 14)
        await history.async_start()
        assert history.query(0, home.now) == []
        await history.async_stop()


async def test_forget(hass, home, real_files, camera):
    history = History(hass, 14)
    await history.async_start()
    event = history.add(at=home.now, key="a", text="x")
    path = history.picture_path(await history.async_picture(event, "camera.drive"))
    await history.async_stop()
    await async_forget_history(hass)
    assert not path.exists() and not (real_files / KEY).exists()
