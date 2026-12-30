"""A pretend home for the rules. Loads the engine by its folder, so Home Assistant isn't needed."""

from __future__ import annotations

import importlib.util
import json
import sys
from pathlib import Path

ENGINE = Path(__file__).parents[2] / "custom_components" / "house_lookout" / "engine"

if "lookout_rules" not in sys.modules:
    spec = importlib.util.spec_from_file_location(
        "lookout_rules", ENGINE / "__init__.py", submodule_search_locations=[str(ENGINE)]
    )
    sys.modules["lookout_rules"] = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(sys.modules["lookout_rules"])

from lookout_rules import Engine  # noqa: E402
from lookout_rules.types import (  # noqa: E402
    Area,
    Config,
    Kind,
    LightsChanged,
    Mode,
    Opened,
    Press,
    Pressed,
    Record,
    Seen,
    SetMode,
    SirenOff,
    SirenOn,
    Step,
    Tell,
    Upstairs,
)

T0 = 1_800_000_000.0

AREAS = (
    Area("drive", "Driveway", Kind.FRONT, hand_siren=True),
    Area("garden", "Garden", Kind.PRIVATE),
    Area("car", "Car", Kind.CAR),
    Area("front", "Front door", Kind.WAY_IN),
    Area("back", "Back door", Kind.WAY_IN),
    Area("hall", "Hall", Kind.INSIDE),
    Area("lounge", "Lounge", Kind.INSIDE),
)


class Home:
    """Runs an engine as the caller should: tick at every wake_at. Times are from T0."""

    def __init__(self, mode: Mode = Mode.OFF, settle: bool = True, **config) -> None:
        self.config = Config(**{"areas": AREAS, **config})
        self.engine = Engine(self.config, None, T0)
        self.t = 0.0
        self.log: list[tuple[float, object]] = []
        if mode is not Mode.OFF:
            self.mode(mode)
            if settle:
                if self.config.has_upstairs:
                    self.up()
                    self.up(False)
                self.to(700)
                self.log.clear()

    # Time

    def _add(self, actions) -> list:
        self.log += [(self.t, action) for action in actions]
        json.dumps(self.engine.memory())
        return actions

    def to(self, t: float) -> None:
        for _ in range(10_000):
            wake = self.engine.wake_at()
            if wake is None or wake - T0 > t:
                self.t = max(self.t, t)
                return
            self.t = max(self.t, wake - T0)
            self._add(self.engine.tick(T0 + self.t))
        raise AssertionError("tick() isn't getting anywhere")

    def wait(self, seconds: float) -> None:
        self.to(self.t + seconds)

    def send(self, event) -> list:
        return self._add(self.engine.handle(event, T0 + self.t))

    def late(self, seconds: float) -> list:
        """The caller was stuck, and ticks only now."""
        self.t += seconds
        return self._add(self.engine.tick(T0 + self.t))

    def restart(self, down: float = 0.0, config: Config | None = None) -> list:
        memory = json.loads(json.dumps(self.engine.memory()))
        self.t += down
        self.config = config or self.config
        self.engine = Engine(self.config, memory, T0 + self.t)
        return self._add(self.engine.start(T0 + self.t))

    # Things that happen

    def mode(self, mode: Mode, automatic: bool = False) -> list:
        return self.send(SetMode(mode, "Sam", automatic))

    def see(self, area: str, on: bool = True, person: bool = True, device: str = "") -> list:
        return self.send(Seen(area, device or f"{area}_1", on, person))

    def flicker(self, area: str = "hall", on: bool = True, device: str = "cam") -> list:
        """A camera notices movement, and can't say it's a person."""
        return self.send(Seen(area, device, on, False, picture=on))

    def lights(self, area: str = "hall") -> list:
        """Home Assistant switches a light."""
        return self.send(LightsChanged(area))

    def blip(self, area: str, person: bool = True, device: str = "") -> list:
        return self.see(area, True, person, device) + self.see(area, False, person, device)

    def open(self, area: str, on: bool = True, device: str = "") -> list:
        return self.send(Opened(area, device or f"{area}_contact", on))

    def up(self, on: bool = True) -> list:
        return self.send(Upstairs(on, "landing"))

    def press(self, press: Press, area: str | None = None) -> list:
        return self.send(Pressed(press, "Sam", area))

    # What it did

    def all(self, kind) -> list:
        return [action for _, action in self.log if isinstance(action, kind)]

    def times(self, kind, key: str | None = None) -> list[float]:
        return [
            t
            for t, action in self.log
            if isinstance(action, kind) and (key is None or getattr(action, "key", None) == key)
        ]

    @property
    def tells(self) -> list[str]:
        return [tell.key for tell in self.all(Tell)]

    @property
    def records(self) -> list[str]:
        return [record.key for record in self.all(Record)]

    @property
    def steps(self) -> list[str]:
        return [step.step for step in self.all(Step)]

    @property
    def sirens(self) -> list:
        return self.all(SirenOn) + self.all(SirenOff)

    def tell(self, key: str) -> Tell:
        [tell] = [tell for tell in self.all(Tell) if tell.key == key]
        return tell

    @property
    def view(self) -> dict:
        return self.engine.view(T0 + self.t)

    @property
    def level(self) -> str:
        return self.view["level"]
