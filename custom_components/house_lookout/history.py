"""What happened, with pictures. Nothing here ever holds up an alert."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import secrets
import shutil
from datetime import datetime, timedelta
from pathlib import Path
from typing import Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.event import async_track_time_interval
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN
from .engine.types import Level

_LOGGER = logging.getLogger(__name__)
_SAVE_AFTER = 60  # Writing the file for every movement would wear out an SD card.
_SAVE_SOON = 5
_URGENT = (Level.URGENT, Level.ENTRY, Level.WARNING, Level.BREAK_IN, Level.CHECKING)
_MOST_EVENTS = 5000
_MOST_WHY = 100
_MOST_BYTES = 1024**3
_BIGGEST = 10 * 1024**2
_TIDY = timedelta(hours=1)
_KINDS = {"image/png": "png", "image/webp": "webp"}  # Everything else is a jpg.

type Entry = dict[str, Any]


class History:
    """Keeps events and their pictures.

    An event is {"id", "at", "end", "key", "level", "area", "text", "why", "practice",
    "incident", "pictures"}. Its pictures are IDs for picture_path().
    """

    def __init__(self, hass: HomeAssistant, days: int) -> None:
        """Prepare."""
        self._hass = hass
        self._days = days
        self._events: dict[str, Entry] = {}  # Oldest first.
        self._folder = Path(hass.config.path(DOMAIN, "pictures"))
        self._pictures: dict[str, tuple[str, int, float]] = {}  # ID: file, bytes, when.
        self._tasks: set[asyncio.Task[Any]] = set()
        self._failed: set[str] = set()
        self._store = _store(hass)
        self._save_at: float | None = None
        self._stop: CALLBACK_TYPE | None = None

    async def async_start(self) -> None:
        """Load what was saved, and tidy it."""
        try:
            saved = await self._store.async_load()
            events = [event for event in (saved or {})["events"] if _usable(event)] if saved else []
        except (HomeAssistantError, KeyError, TypeError) as err:
            _LOGGER.error("The saved history can't be used, so it starts again: %s", err)
            events = []
        # Anything added while the file was being read stays.
        self._events = {event["id"]: event for event in events} | self._events
        self._pictures |= await self._hass.async_add_executor_job(_find_pictures, self._folder)
        await self._async_tidy()
        self._stop = async_track_time_interval(self._hass, self._async_tidy, _TIDY)

    async def async_stop(self) -> None:
        """Give pictures on their way a moment, then save everything."""
        if self._stop:
            self._stop()
            self._stop = None
        if self._tasks:
            await asyncio.wait(self._tasks, timeout=3)
            for task in tuple(self._tasks):
                task.cancel()
        await self._store.async_save(self._data())

    def set_days(self, days: int) -> None:
        """Change how long events are kept. The next tidy uses it."""
        self._days = days

    # ----- Events -----

    @callback
    def add(
        self,
        *,
        at: float,
        key: str,
        text: str,
        level: str = Level.QUIET,
        area: str | None = None,
        incident: str | None = None,
        practice: bool = False,
        why: list[dict[str, Any]] | None = None,
        end: float | None = None,
        mode: str | None = None,
    ) -> str:
        """Add an event and return its ID. `why` is a list of {"at", "text"}.

        `mode` is for a change of mode: what it was changed to.
        """
        event_id = secrets.token_hex(8)
        self._events[event_id] = {
            "id": event_id,
            "at": at,
            "end": end,
            "key": key,
            "level": str(level),
            "area": area,
            "text": text,
            "why": list(why or ())[:_MOST_WHY],
            "practice": practice,
            "incident": incident,
            "pictures": [],
        }
        if mode:
            self._events[event_id]["mode"] = mode
        while len(self._events) > _MOST_EVENTS:
            del self._events[next(iter(self._events))]
        self._save_later(level)
        return event_id

    @callback
    def close(self, event_id: str, end: float, text: str | None = None) -> None:
        """Say when an event ended, and what it came to if that changed."""
        if event := self._events.get(event_id):
            event["end"] = end
            event["text"] = text or event["text"]
            self._save_later(event["level"])

    @callback
    def end(self, event_id: str, at: float) -> None:
        """Say when an event ended, unless that is known already."""
        if (event := self._events.get(event_id)) and event["end"] is None:
            self.close(event_id, at)

    @callback
    def change(self, event_id: str, **new: Any) -> None:
        """Change what an event came to: its key, level, text or practice."""
        if event := self._events.get(event_id):
            event.update(new)
            self._save_later(event["level"])

    @callback
    def add_why(self, event_id: str, at: float, text: str) -> None:
        """Add a line to the reasons for an event."""
        event = self._events.get(event_id)
        if event and len(event["why"]) < _MOST_WHY:
            event["why"].append({"at": at, "text": text})
            self._save_later(event["level"])

    @callback
    def query(self, start: float, end: float) -> list[Entry]:
        """Events that were going on between two times, oldest first."""
        return [
            {
                **event,
                "why": list(event["why"]),
                "pictures": [picture for picture in event["pictures"] if picture in self._pictures],
            }
            for event in sorted(self._events.values(), key=lambda event: event["at"])
            if event["at"] <= end and max(event["at"], event["end"] or 0) >= start
        ]

    # ----- Pictures -----

    @callback
    def snapshot(self, event_id: str, camera: str) -> asyncio.Task[str | None]:
        """Start taking a picture for an event. Await the result, or leave it to finish."""
        task = self._hass.async_create_background_task(
            self.async_picture(event_id, camera), f"{DOMAIN} picture"
        )
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def async_picture(self, event_id: str, camera: str, timeout: float = 10) -> str | None:
        """Take a picture from a camera entity. Return its ID, or None if that failed."""
        try:
            # Imported here, because a home without cameras may lack what it needs.
            from homeassistant.components.camera import async_get_image

            async with asyncio.timeout(timeout):
                image = await async_get_image(self._hass, camera, timeout=max(1, int(timeout)))
            if not image.content or len(image.content) > _BIGGEST:
                raise ValueError("the picture was empty or too big")
            picture_id = secrets.token_hex(16)
            kind = _KINDS.get(image.content_type, "jpg")
            name = f"{picture_id}.{kind}"
            now = dt_util.utcnow().timestamp()
            await self._hass.async_add_executor_job(_write, self._folder / name, image.content, now)
        except Exception as err:  # noqa: BLE001  # A camera can fail in any way it likes.
            if camera not in self._failed:
                self._failed.add(camera)
                # Only the kind of error: the message can hold a camera's password.
                _LOGGER.warning("No picture from %s: %s", camera, type(err).__name__)
            return None
        self._failed.discard(camera)
        self._pictures[picture_id] = name, len(image.content), now
        if event := self._events.get(event_id):
            event["pictures"].append(picture_id)
            self._save_later(event["level"])
        if self._bytes() > _MOST_BYTES:
            await self._async_tidy()
        return picture_id

    def picture_path(self, picture_id: str) -> Path | None:
        """Where a picture's file is, if there is one."""
        found = self._pictures.get(picture_id)
        return self._folder / found[0] if found else None

    def _bytes(self) -> int:
        return sum(size for _, size, _ in self._pictures.values())

    # ----- Keeping it small -----

    async def _async_tidy(self, _now: datetime | None = None) -> None:
        """Forget what is too old, then the oldest pictures if they take too much room."""
        cutoff = dt_util.utcnow().timestamp() - self._days * 86400
        kept = {
            event_id: event
            for event_id, event in self._events.items()
            if max(event["at"], event["end"] or 0) >= cutoff
        }
        if len(kept) != len(self._events):
            self._events = kept
            self._save_later(Level.QUIET)
        room = self._bytes()
        names = []
        for picture_id, (name, size, when) in sorted(
            self._pictures.items(), key=lambda item: item[1][2]
        ):
            if when >= cutoff and room <= _MOST_BYTES:
                break
            room -= size
            names.append(name)
            del self._pictures[picture_id]
        if names:
            for event in self._events.values():
                event["pictures"] = [
                    picture for picture in event["pictures"] if picture in self._pictures
                ]
            await self._hass.async_add_executor_job(_delete, self._folder, names)

    # ----- The file -----

    @callback
    def _save_later(self, level: str) -> None:
        """Save within a minute, or sooner for something serious. Never put it off."""
        delay = _SAVE_SOON if level in _URGENT else _SAVE_AFTER
        when = self._hass.loop.time() + delay
        if self._save_at is None or when < self._save_at:
            self._save_at = when
            self._store.async_delay_save(self._data, delay)

    def _data(self) -> dict[str, Any]:
        self._save_at = None
        return {"events": list(self._events.values())}


def _store(hass: HomeAssistant) -> Store[dict[str, Any]]:
    return Store(hass, 1, f"{DOMAIN}.history", private=True, atomic_writes=True)


def _usable(event: Any) -> bool:
    return (
        isinstance(event, dict)
        and {"id", "at", "end", "key", "level", "text", "why", "pictures"} <= event.keys()
        and isinstance(event["at"], (int, float))
        and isinstance(event["end"], (int, float, type(None)))
        and isinstance(event["why"], list)
        and isinstance(event["pictures"], list)
    )


def _write(path: Path, content: bytes, when: float) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    part = path.with_suffix(".part")
    try:
        part.write_bytes(content)
        os.utime(part, (when, when))  # Read back after a restart, to know its age.
        os.replace(part, path)
    except OSError:
        part.unlink(missing_ok=True)
        raise


def _delete(folder: Path, names: list[str]) -> None:
    for name in names:
        try:
            (folder / name).unlink(missing_ok=True)
        except OSError as err:
            _LOGGER.warning("An old picture couldn't be deleted: %s", err)


def _find_pictures(folder: Path) -> dict[str, tuple[str, int, float]]:
    found = {}
    if not folder.is_dir():
        return found
    for path in folder.iterdir():
        if re.fullmatch(r"[0-9a-f]{32}\.(jpg|png|webp)", path.name):
            stat = path.stat()
            found[path.stem] = path.name, stat.st_size, stat.st_mtime
        elif path.suffix == ".part":
            path.unlink(missing_ok=True)
    return found


async def async_forget_history(hass: HomeAssistant) -> None:
    """Delete every event and picture."""
    await _store(hass).async_remove()
    folder = Path(hass.config.path(DOMAIN, "pictures"))
    await hass.async_add_executor_job(shutil.rmtree, folder, True)
