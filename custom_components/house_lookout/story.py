"""Makes the history readable: one event for each thing that happened, with its steps as why.

The rules record many short lines. Lines about one incident become one event, whose words are
those of the worst moment. Someone outside has an event for each area, because the timeline
has a line for each.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.core import callback

from .engine.types import Level, Record, Snapshot
from .history import History

_BY_AREA = ("seen", "lingering", "still_there", "quieter", "left")
# With nothing else to say, more of the same is one event.
_REPEATS = ("seen", "moving_inside", "moving_lights")
_TOGETHER = 600
_MOST = 50  # Incidents remembered.
_LEVELS = list(Level)


@dataclass(slots=True)
class _Event:
    id: str
    at: float
    text: str
    level: Level
    by_area: bool
    alone: bool = True  # Its first line isn't among its steps yet.


class Story:
    """Puts what the rules record into History."""

    def __init__(self, history: History, cameras: Callable[[str], list[str]]) -> None:
        """Prepare. cameras gives the camera entities of an area, the main one first."""
        self._history = history
        self._cameras = cameras
        self._incidents: dict[str, dict[str | None, _Event]] = {}
        self._last: dict[tuple[str, str | None], tuple[str, float]] = {}
        self._pictures: dict[str, str] = {}  # Each incident's latest.

    @callback
    def start(self, now: float) -> None:
        """Carry on with incidents from before a restart."""
        for event in self._history.query(now - 86400, now):
            if event.get("incident") and event["level"] in _LEVELS:
                by_area = event["key"] in _BY_AREA and event["level"] != Level.QUIET
                found = _Event(
                    event["id"],
                    event["at"],
                    event["text"],
                    Level(event["level"]),
                    by_area,
                    not event["why"],
                )
                area = event["area"] if by_area else None
                self._incidents.setdefault(event["incident"], {})[area] = found

    def picture(self, incident: str) -> str | None:
        """Give an incident's latest picture."""
        return self._pictures.get(incident)

    @callback
    def record(self, record: Record, text: str, now: float) -> None:
        """Add one line."""
        incident = record.incident
        if record.key in ("fault", "fault_over"):
            incident = f"fault {record.params.get('name')}"
        if incident is None or (record.level is Level.QUIET and record.key in _REPEATS):
            self._short(record, text, now)
            return
        events = self._incidents.setdefault(incident, {})
        while len(self._incidents) > _MOST:
            del self._incidents[next(iter(self._incidents))]
        by_area = record.key in _BY_AREA
        if by_area:
            found = [events[record.area]] if record.area in events else []
        else:  # "It's fine" is about every area.
            found = list(events.values())
        if not found:
            events[record.area if by_area else None] = self._add(record, text, now, incident)
        for event in found:
            self._more(event, record, text, now)
        if record.key == "fault_over":
            del self._incidents[incident]

    def _add(self, record: Record, text: str, now: float, incident: str | None) -> _Event:
        event_id = self._history.add(
            at=now,
            key=record.key,
            text=text,
            level=record.level,
            area=record.area,
            incident=incident,
            practice=record.practice,
            mode=record.params.get("mode") if record.key == "mode" else None,
        )
        return _Event(event_id, now, text, record.level, record.key in _BY_AREA)

    def _more(self, event: _Event, record: Record, text: str, now: float) -> None:
        at = now
        if record.key == "left":  # This comes a while after they went.
            at = min(now, event.at + record.params.get("seconds", 0))
        self.note(event, at, text)
        new: dict[str, Any] = {}
        # Stopping the alarm isn't a worse moment than the alarm.
        worse = _LEVELS.index(record.level) > _LEVELS.index(event.level)
        worse = worse or record.key == "restarted_during"  # The countdown it was in is over.
        if worse and record.level is not Level.CHECKING:
            event.level = record.level
            event.text = text
            new = {"key": record.key, "level": str(record.level), "text": text}
        if record.practice:
            new["practice"] = True
        if new:
            self._history.change(event.id, **new)
        if not event.by_area or record.key == "left":
            self._history.close(event.id, at)

    def note(self, event: _Event, at: float, text: str) -> None:
        """Add a step to an event."""
        if event.alone:
            event.alone = False
            self._history.add_why(event.id, event.at, event.text)
        self._history.add_why(event.id, at, text)

    def _short(self, record: Record, text: str, now: float) -> None:
        """Add something that is an event by itself."""
        about = record.key, record.area
        if record.key in _REPEATS:
            last, at = self._last.get(about, ("", 0.0))
            if last and now - at < _TOGETHER:
                self._last[about] = last, now
                self._history.close(last, now)
                return
        event = self._add(record, text, now, record.incident)
        self._last[about] = event.id, now
        if record.incident:
            self._incidents[record.incident] = {None: event}  # For its picture.

    @callback
    def looked(self, incident: str, area: str, now: float, text: str) -> None:
        """Add what the AI saw."""
        if event := self._incidents.get(incident, {}).get(area):
            self.note(event, now, f"The camera shows: {text}")

    @callback
    def over(self, area: str | None, now: float) -> None:
        """Nobody is followed in an area any more."""
        for events in self._incidents.values():
            if area in events and area is not None:
                self._history.end(events.pop(area).id, now)

    @callback
    def snapshot(self, snapshot: Snapshot) -> None:
        """Take one picture with each camera of the area."""
        events = self._incidents.get(snapshot.incident, {})
        event = events.get(snapshot.area) or events.get(None)
        if event is None:
            return
        for index, camera in enumerate(self._cameras(snapshot.area)):

            def taken(task: asyncio.Task[str | None], main: bool = index == 0) -> None:
                picture = None if task.cancelled() else task.result()
                if picture and (main or snapshot.incident not in self._pictures):
                    self._pictures[snapshot.incident] = picture
                    while len(self._pictures) > _MOST:
                        del self._pictures[next(iter(self._pictures))]

            self._history.snapshot(event.id, camera).add_done_callback(taken)
