"""What goes into the rules and what comes out. Shared by every part, so keep it still.

Nothing here imports Home Assistant. Times are Unix seconds, passed in by the caller.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class Mode(StrEnum):
    OFF = "off"
    NIGHT = "night"
    AWAY = "away"


class Kind(StrEnum):
    FRONT = "front"
    PRIVATE = "private"
    CAR = "car"
    WAY_IN = "way_in"
    INSIDE = "inside"


class Level(StrEnum):
    """How bad it is now. The order matters."""

    QUIET = "quiet"
    SEEN = "seen"  # Someone is outside, not long enough to say anything.
    LINGERING = "lingering"  # The first alert has gone out.
    URGENT = "urgent"
    ENTRY = "entry"  # Counting down to the code.
    WARNING = "warning"  # The spoken warning before sirens when no door opened.
    BREAK_IN = "break_in"
    CHECKING = "checking"  # Sirens stopped with the code. "Is everything OK?"


# ---------- Settings the rules need ----------


@dataclass(frozen=True, slots=True)
class Area:
    id: str
    name: str
    kind: Kind
    modes: frozenset[Mode] = frozenset({Mode.NIGHT, Mode.AWAY})
    first: int = 30
    second: int = 120
    hand_siren: bool = False


@dataclass(frozen=True, slots=True)
class Config:
    areas: tuple[Area, ...] = ()
    entry_seconds: int = 45
    warning_seconds: int = 30
    siren_seconds: int = 180
    hold_seconds: int = 600
    resume_seconds: int = 300  # Coming back within this long continues the count.
    gap_seconds: int = 20  # A shorter gap doesn't stop the count.
    settle_seconds: int = 600  # How long inside must be still.
    pair_seconds: int = 120  # Two inside devices within this long belong together.
    signs: int = 2
    movers: bool = False  # Pets or a robot vacuum: movement alone never sounds a siren.
    has_upstairs: bool = False
    practice_until: float | None = None
    sounders: bool = True  # Whether any break-in siren was chosen.


# ---------- In ----------


@dataclass(frozen=True, slots=True)
class SetMode:
    mode: Mode
    by: str = ""
    automatic: bool = False


@dataclass(frozen=True, slots=True)
class Seen:
    """A person or movement started (on) or stopped."""

    area: str
    device: str
    on: bool
    person: bool = False
    picture: bool = False  # Only a camera's movement, which a change of light can set off.


@dataclass(frozen=True, slots=True)
class LightsChanged:
    """Home Assistant itself has just switched a light that this area's camera can see."""

    area: str


@dataclass(frozen=True, slots=True)
class Opened:
    """A door, window, boot or car lock opened (on) or closed."""

    area: str
    device: str
    on: bool


@dataclass(frozen=True, slots=True)
class Upstairs:
    on: bool
    device: str = ""


@dataclass(frozen=True, slots=True)
class Arrived:
    """Someone who lives here, or their car, has just come home."""

    who: str


@dataclass(frozen=True, slots=True)
class CarHome:
    area: str
    home: bool | None  # None when it can't be told. Then the car is watched.


@dataclass(frozen=True, slots=True)
class Device:
    """A chosen device stopped answering, or came back."""

    device: str
    area: str | None
    name: str
    ok: bool


class Press(StrEnum):
    FINE = "fine"  # "It's fine"
    GOING_OUT = "going_out"  # "I'm going outside"
    ITS_ME = "its_me"  # Ends a countdown or warning. Already allowed by the caller.
    STOP = "stop"  # Stops sirens. Already allowed by the caller.
    ALL_OK = "all_ok"  # After the code: turn Lookout off.
    SOUND_AGAIN = "sound_again"  # After the code: sirens again.
    HAND_SIREN = "hand_siren"  # Press and hold, needs area.
    STOP_HAND_SIREN = "stop_hand_siren"
    ALERTS_ON = "alerts_on"  # Ends a hold now.


@dataclass(frozen=True, slots=True)
class Pressed:
    press: Press
    by: str = ""
    area: str | None = None


@dataclass(frozen=True, slots=True)
class Quieten:
    """The AI check is sure this is next door. It can only make a linger quieter."""

    area: str


type Event = (
    SetMode
    | Seen
    | LightsChanged
    | Opened
    | Upstairs
    | Arrived
    | CarHome
    | Device
    | Pressed
    | Quieten
)


# ---------- Out ----------


@dataclass(frozen=True, slots=True)
class LightOn:
    """Light the area, only if it is dark. The doer checks that."""

    area: str


@dataclass(frozen=True, slots=True)
class LightFlash:
    area: str


@dataclass(frozen=True, slots=True)
class LightRestore:
    area: str


@dataclass(frozen=True, slots=True)
class Snapshot:
    area: str
    incident: str


@dataclass(frozen=True, slots=True)
class Tell:
    """Tell phones, and speakers when speak is set. The doer picks them by mode."""

    key: str  # A message in wording.py.
    level: Level
    mode: Mode
    incident: str | None = None
    area: str | None = None
    params: dict[str, Any] = field(default_factory=dict)
    urgent: bool = False  # Past silent mode.
    speak: bool = False
    phone: bool = True
    backup: bool = False
    buttons: tuple[Press, ...] = ()


@dataclass(frozen=True, slots=True)
class Clear:
    """Take an incident's notification away, because it's over."""

    incident: str


@dataclass(frozen=True, slots=True)
class SirenOn:
    """Sound sirens. area is None for the break-in sirens."""

    area: str | None
    until: float


@dataclass(frozen=True, slots=True)
class SirenOff:
    """Stop every siren, now."""


@dataclass(frozen=True, slots=True)
class Record:
    """One line of history."""

    key: str
    level: Level
    area: str | None = None
    incident: str | None = None
    params: dict[str, Any] = field(default_factory=dict)
    practice: bool = False  # What it would have done.


@dataclass(frozen=True, slots=True)
class Step:
    """A point where the user may have chosen a script: seen, first, second, entry, break_in, over."""

    step: str
    area: str | None = None


@dataclass(frozen=True, slots=True)
class ModeIs:
    mode: Mode
    by: str = ""


type Action = (
    LightOn
    | LightFlash
    | LightRestore
    | Snapshot
    | Tell
    | Clear
    | SirenOn
    | SirenOff
    | Record
    | Step
    | ModeIs
)
