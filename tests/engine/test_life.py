"""A pretend month of ordinary life in two homes, and then the break-ins.

Terrace: two people, no trackers, nothing upstairs, no pets. Night is turned on by hand.
Villa: sensors upstairs, trackers on phones and the car, and maybe a cat and a robot vacuum.
Night comes on at 22:30 whoever is still downstairs, and Away by itself when they forget.
"""

from __future__ import annotations

import heapq
import random
from collections import Counter

import pytest
from lookout_rules.types import (
    Arrived,
    CarHome,
    Device,
    Mode,
    Opened,
    Press,
    Pressed,
    Record,
    Seen,
    SirenOff,
    SirenOn,
    Tell,
    Upstairs,
)
from pretend import AREAS, T0, Home

NIGHT, AWAY, OFF = Mode.NIGHT, Mode.AWAY, Mode.OFF
MINUTE, HOUR, DAY = 60, 3600, 86400
SEEDS = range(6)
DAYS = 30


class Life(Home):
    def __init__(self, villa: bool, seed: int, pets: bool = False, **config) -> None:
        self.villa = villa
        self.has_pets = pets
        self.ignores = 0.0  # How many spoken countdowns at Night nobody answers.
        self.no_phone = False  # At Night they go downstairs without it.
        self.rng = random.Random(seed)
        self.queue: list = []
        self.order = 0
        self.up_at = 0.0  # When Home Assistant is next running, and settled.
        self.raw: dict[str, bool] = {}
        self.blocked: set[str] = set()  # On when it came back: counts after its next off.
        self.someone_in = True
        super().__init__(has_upstairs=villa, movers=pets, **config)

    def _add(self, actions) -> list:
        self.log += [(self.t, action) for action in actions]
        for action in actions:
            if isinstance(action, Tell) and action.key in ("entry", "warning"):
                if self.someone_in and self.answers(action):
                    self.at(self.t + self.rng.uniform(6, 28), self.code)
        return actions

    def answers(self, tell: Tell) -> bool:
        if tell.mode is not NIGHT:
            return True
        return not self.no_phone and (not self.ignores or self.rng.random() >= self.ignores)

    # The part Home Assistant plays

    def at(self, t: float, what, *args) -> None:
        self.order += 1
        heapq.heappush(self.queue, (t, self.order, what, args))

    def run(self, until: float) -> None:
        while self.queue and self.queue[0][0] <= until:
            t, _, what, args = heapq.heappop(self.queue)
            self.to(max(t, self.t))
            what(*args)
        self.to(until)

    def device(self, make, area: str, device: str, on: bool, *more) -> None:
        self.raw[device] = on
        if self.t < self.up_at:
            if on:
                self.blocked.add(device)
            return
        if not on:
            self.blocked.discard(device)
        if device not in self.blocked:
            self.send(make(area, device, on, *more))

    def sees(self, t: float, area: str, seconds: float, person: bool, device: str = "") -> None:
        device = device or f"{area}_{'person' if person else 'pir'}"
        self.at(t, self.device, Seen, area, device, True, person)
        self.at(t + seconds, self.device, Seen, area, device, False, person)

    def door(self, t: float, area: str, seconds: float = 6) -> None:
        self.at(t, self.device, Opened, area, f"{area}_contact", True)
        self.at(t + seconds, self.device, Opened, area, f"{area}_contact", False)

    def landing(self, t: float) -> None:
        if self.villa:
            for on in (True, False):
                self.at(t + (not on) * 30, self.landing_now, on)

    def landing_now(self, on: bool) -> None:
        if self.t >= self.up_at:
            self.send(Upstairs(on, "landing"))

    def power_cut(self, down: float) -> None:
        self.restart(down)
        self.up_at = self.t + 60
        self.blocked |= {device for device, on in self.raw.items() if on}

    def dropout(self, area: str, device: str, seconds: float) -> None:
        self.raw[device] = False
        self.send(Device(device, area, device, False))
        self.at(self.t + seconds, self.send, Device(device, area, device, True))

    # The people

    def code(self) -> None:
        if self.t < self.up_at:
            self.at(self.up_at + 5, self.code)
            return
        before = self.view["mode"]
        self.send(Pressed(Press.ITS_ME, "Sam"))
        if before == "night" and self.view["mode"] == "off" and self.t % DAY > 22 * HOUR:
            self.at(self.t + 90, self.turn, NIGHT)

    def turn(self, mode: Mode, automatic: bool = False) -> None:
        if self.t < self.up_at:
            self.at(self.up_at + 5, self.turn, mode, automatic)
        elif self.someone_in or automatic or mode is not NIGHT:
            self.mode(mode, automatic)

    def set_in(self, someone: bool) -> None:
        self.someone_in = someone

    def arrive(self) -> None:
        if self.t >= self.up_at:
            self.send(Arrived("Alex"))

    def car_home(self, home: bool) -> None:
        self.send(CarHome("car", home))
        if home:
            self.arrive()

    def walk(self, t: float, person: bool | None = None) -> None:
        """Through the hall and the lounge, and back."""
        person = self.rng.random() < 0.7 if person is None else person
        for area, wait in (("hall", 0), ("lounge", 8), ("hall", 60)):
            self.sees(t + wait, area, self.rng.uniform(5, 40), person)

    def live(self, days: int) -> None:
        for day in range(days):
            self.one_day(day * DAY)
        for _ in range(8):
            t = self.rng.uniform(0, days * DAY)
            self.at(t, self.power_cut, self.rng.uniform(30, 120))
        for _ in range(12):
            area = self.rng.choice(("drive", "garden", "hall", "lounge"))
            t = self.rng.uniform(0, days * DAY)
            self.at(t, self.dropout, area, f"{area}_pir", self.rng.uniform(60, 5000))

    def one_day(self, day: float) -> None:
        rng = self.rng
        self.outside(day)
        if self.has_pets:
            self.pets(day)

        # Getting up. One day in seven somebody is downstairs before Night is off.
        up = day + rng.uniform(6.6, 7.5) * HOUR
        early = rng.random() < 1 / 7
        if early:
            up = day + rng.uniform(5, 6) * HOUR
        self.landing(up)
        self.walk(up + 40)
        if self.villa:
            self.at(day + 6.5 * HOUR, self.turn, OFF, True)
        # Turned off from the phone in bed, unless they forget and do it downstairs.
        off = up + 120 if early or rng.random() < 0.15 else up + 10
        self.at(max(off, day + 6.6 * HOUR), self.turn, OFF)

        # Going out and coming home, most days. Sometimes again in the evening.
        if rng.random() < 0.8:
            self.trip(day + rng.uniform(8, 9.5) * HOUR, rng.uniform(1, 9) * HOUR)
        if rng.random() < 0.25:
            self.trip(day + 19.2 * HOUR, rng.uniform(1, 2.5) * HOUR)
        for _ in range(20):
            self.walk(day + rng.uniform(18.5, 19) * HOUR)

        # The evening. Now and then a late one, watching television and pottering about.
        late = rng.random() < 0.25
        bed = day + (rng.uniform(23.2, 23.9) if late else rng.uniform(22, 22.4)) * HOUR
        t = day + 22 * HOUR
        while t < bed:
            self.sees(t, rng.choice(("hall", "lounge")), rng.uniform(5, 60), rng.random() < 0.7)
            t += rng.uniform(30, 1000)
        if rng.random() < 0.4:  # The bins: out for a minute or two, then back in.
            self.walk(bed - 400)
            self.door(bed - 370, "back")
            self.sees(bed - 368, "garden", rng.uniform(20, 100), True)
            self.door(bed - 250, "back")
            self.walk(bed - 248)
        self.walk(bed - 100)
        self.landing(bed)
        self.at(day + 22.5 * HOUR if self.villa else bed - 20, self.turn, NIGHT, self.villa)

        # A glass of water, and someone turning over in bed.
        if rng.random() < 0.4:
            water = day + 24 * HOUR + rng.uniform(0.3, 4.5) * HOUR
            self.landing(water)
            self.walk(water + 25)
            self.landing(water + 120)
        for _ in range(3):
            self.landing(day + 24 * HOUR + rng.uniform(0.2, 4.8) * HOUR)

    def trip(self, out: float, length: float) -> None:
        rng = self.rng
        forgot = self.villa and rng.random() < 0.3
        if not forgot:
            self.at(out - rng.uniform(15, 50), self.turn, AWAY)
        self.walk(out - 70)
        self.door(out, "front")
        self.sees(out + 3, "drive", rng.uniform(10, 90), True)
        self.at(out + 10, self.set_in, False)
        if self.villa:
            self.door(out + 20, "car", 40)
            self.at(out + rng.uniform(60, 400), self.car_home, False)
        if forgot:
            self.at(out + 300, self.turn, AWAY, True)

        back = out + length
        tracker = self.villa and rng.random() < 0.8
        if tracker:  # Some phones know early, some late.
            self.at(back + rng.uniform(-240, 90), self.arrive)
        self.sees(back - 40, "drive", rng.uniform(10, 45), True)
        if self.villa:  # The car is sometimes slow to say where it is, too.
            self.at(back - 20 + rng.uniform(-120, 60), self.car_home, True)
            self.door(back - 20, "car", 15)
        self.at(back - 1, self.set_in, True)
        self.door(back, "front", rng.uniform(4, 60))
        self.sees(back + rng.uniform(2, 8), "hall", rng.uniform(5, 40), True)
        self.at(back + rng.uniform(6, 38), self.code)
        self.sees(back + 45, "lounge", 30, True)
        self.at(back + 400, self.turn, OFF)

    def outside(self, day: float) -> None:
        rng = self.rng
        for _ in range(40):  # Past the house.
            self.sees(day + rng.uniform(6, 24) * HOUR, "drive", rng.uniform(1, 12), True)
        for _ in range(rng.randrange(4)):  # Deliveries.
            t = day + rng.uniform(8, 21) * HOUR
            self.sees(t, "drive", rng.uniform(15, 50), True)
            self.sees(t + 5, "front", rng.uniform(5, 30), True)
        if rng.random() < 0.3:  # A neighbour having a chat.
            t = day + rng.uniform(9, 23) * HOUR
            self.sees(t, "drive", rng.uniform(60, 400), True)
        for _ in range(12):  # Cats, foxes and branches.
            area = rng.choice(("drive", "garden"))
            self.sees(day + rng.uniform(0, 24) * HOUR, area, rng.uniform(3, 40), False)

    def pets(self, day: float) -> None:
        rng = self.rng
        for _ in range(60):
            area = rng.choice(("hall", "lounge"))
            self.sees(day + rng.uniform(0, 24) * HOUR, area, rng.uniform(3, 30), False)
        t = day + 11 * HOUR
        while t < day + 11.75 * HOUR:
            self.sees(t, rng.choice(("hall", "lounge")), rng.uniform(5, 20), False)
            t += rng.uniform(20, 60)


def month(villa: bool, seed: int) -> Life:
    life = Life(villa, seed)
    life.live(DAYS)
    life.run(DAYS * DAY)
    return life


@pytest.mark.parametrize("villa", [False, True], ids=["terrace", "villa"])
def test_ordinary_life_never_sounds_a_siren(villa):
    urgent: Counter = Counter()
    ordinary: Counter = Counter()
    aloud = 0
    for seed in SEEDS:
        life = month(villa, seed)
        assert not life.all(SirenOn), sequence(life)
        tells = life.all(Tell)
        assert {"entry", "one_sign", "lingering"} <= {tell.key for tell in tells}
        urgent.update(tell.key for tell in tells if tell.urgent)
        ordinary.update(tell.key for tell in tells if not tell.urgent)
        aloud += sum(tell.speak and tell.mode is NIGHT for tell in tells)
    each = {key: round(count / len(SEEDS), 1) for key, count in urgent.items()}
    print("\nEach month, urgent:", round(urgent.total() / len(SEEDS), 1), each)
    print("ordinary:", {key: round(n / len(SEEDS), 1) for key, n in ordinary.items()})
    print("spoken at Night:", round(aloud / len(SEEDS), 1))


def sequence(life: Life) -> str:
    """What led to the first siren."""
    when = life.times(SirenOn)[0]
    lines = [f"{t - when:8.1f} {a}" for t, a in life.log if when - 400 <= t <= when]
    return f"day {when // DAY}, {when % DAY / HOUR:.2f} h\n" + "\n".join(lines)


# ---------- Break-ins ----------


def quiet_house(villa: bool, seed: int, mode: Mode) -> Life:
    """Some days of ordinary life, then nobody about: asleep or out."""
    life = Life(villa, seed)
    life.live(2)
    life.run(2 * DAY)
    life.queue.clear()
    life.someone_in = False
    life.up_at = 0
    life.blocked.clear()  # Everything has gone off by now.
    life.to(2 * DAY + 100)
    for area in ("drive", "garden", "hall", "lounge", "front"):
        for device in (f"{area}_person", f"{area}_pir"):
            life.send(Device(device, area, device, True))
            life.send(Seen(area, device, False))
    for area in ("front", "back", "car"):
        life.send(Opened(area, f"{area}_contact", False))
    life.mode(OFF)
    life.mode(mode)
    life.landing(life.t + 1)
    life.run(life.t + 2000)
    assert life.view["inside"] == "watching" and life.level == "quiet"
    life.log.clear()
    return life


def before_hold(life: Life) -> None:
    life.press(Press.FINE)


def before_restart(life: Life) -> None:
    life.power_cut(90)
    life.wait(61)


def before_waiting(life: Life) -> None:
    """Turned on again, with nobody moving in the last minute."""
    mode = Mode(life.view["mode"])
    life.wait(100)
    life.mode(OFF)
    life.mode(mode, automatic=True)


def before_loitering(life: Life) -> None:
    life.sees(life.t, "drive", 100, True)
    life.run(life.t + 100)


def nothing(life: Life) -> None:
    pass


BEFORE = [nothing, before_hold, before_restart, before_loitering]


def caught(life: Life, within: float, start: float) -> None:
    ons, offs = life.times(SirenOn), life.times(SirenOff)
    assert len(ons) == 1 and ons[0] - start <= within, life.log
    assert life.tell("break_in").urgent and life.tell("break_in").backup
    assert len(offs) == 1 and offs[0] == ons[0] + 180
    assert life.all(SirenOn)[0].area is None


@pytest.mark.parametrize("villa", [False, True], ids=["terrace", "villa"])
@pytest.mark.parametrize("mode", [NIGHT, AWAY])
@pytest.mark.parametrize("before", [*BEFORE, before_waiting])
def test_forced_door_is_caught(villa, mode, before):
    for seed in range(4):
        for pause in (3, 30, 46, 200):  # Before the burglar is seen inside.
            life = quiet_house(villa, seed, mode)
            before(life)
            start = life.t
            life.door(start, "back", 5)
            person = seed % 2 == 0
            life.sees(start + pause, "hall", 10, person)
            life.sees(start + pause + 20, "lounge", 10, person)
            life.run(start + 1500)
            caught(life, max(45, pause), start)


@pytest.mark.parametrize("villa", [False, True], ids=["terrace", "villa"])
@pytest.mark.parametrize("mode", [NIGHT, AWAY])
@pytest.mark.parametrize("before", BEFORE)
def test_window_entry_seen_only_inside_is_caught(villa, mode, before):
    for seed in range(4):
        for pause in (3, 60, 119):
            life = quiet_house(villa, seed, mode)
            before(life)
            start = life.t
            life.sees(start, "lounge", 2, True)
            life.sees(start + pause, "hall", 10, True)
            life.run(start + 1500)
            caught(life, pause + 30, start)
            assert life.tell("one_sign").urgent


@pytest.mark.parametrize("mode", [NIGHT, AWAY])
def test_window_entry_with_pets_and_no_person_seen_is_told(mode):
    """As the rules say: with movers, movement alone alerts but never sounds."""
    life = quiet_house(True, 1, mode)
    life.sees(life.t, "lounge", 2, False)
    life.sees(life.t + 20, "hall", 10, False)
    life.run(life.t + 1500)
    assert life.tell("one_sign").urgent and not life.all(SirenOn)


@pytest.mark.parametrize("before, siren", [(before_waiting, False), (Home.up, False)])
def test_window_entry_while_not_watched_is_only_recorded(before, siren):
    """As the rules say: at Night, waiting and let off only record."""
    life = quiet_house(True, 1, NIGHT)
    before(life)
    life.log.clear()
    life.sees(life.t + 10, "lounge", 5, True)
    life.sees(life.t + 40, "hall", 5, True)
    life.run(life.t + 1500)
    assert life.records == ["moving_inside"] * 2 and not life.tells


def test_forced_door_just_after_movement_upstairs_is_taken_for_a_resident():
    """As the rules say, and worth knowing: this one isn't caught."""
    life = quiet_house(True, 1, NIGHT)
    life.up()
    life.wait(50)
    life.log.clear()
    life.door(life.t, "back")
    life.sees(life.t + 5, "hall", 10, True)
    life.sees(life.t + 15, "lounge", 10, True)
    life.run(life.t + 1500)
    assert "went_out" in life.records and not life.tells


@pytest.mark.parametrize("comes_down", [30, 200])
def test_going_down_to_look_at_a_door_with_no_code_sounds(comes_down):
    """As the rules say, and worth knowing: a resident checking the door is a break-in."""
    life = quiet_house(True, 1, NIGHT)
    life.door(life.t, "back")
    life.landing(life.t + comes_down - 10)
    life.sees(life.t + comes_down, "hall", 10, True)
    life.run(life.t + 1500)
    assert len(life.all(SirenOn)) == 1


def test_leaving_more_than_a_minute_after_away_needs_the_code():
    """As the rules say, and worth knowing: slow to leave, and the sirens sound at 45 s."""
    life = Life(False, 1)
    life.mode(AWAY)
    life.someone_in = False
    life.door(70, "front")
    life.sees(73, "hall", 5, True)
    life.run(500)
    assert life.times(SirenOn) == [115]


def test_practice_month_never_sounds():
    life = Life(False, 1, practice_until=T0 + DAYS * DAY)
    life.live(3)
    life.run(3 * DAY)
    life.mode(OFF)
    life.mode(AWAY, automatic=True)
    life.someone_in = False
    life.queue.clear()
    life.door(life.t + 100, "back")
    life.sees(life.t + 110, "hall", 10, True)
    life.run(life.t + 1000)
    assert not life.all(SirenOn)
    assert [r.key for r in life.all(Record) if r.practice] == ["would_sirens"]


def test_only_the_named_areas_have_a_hand_siren():
    allowed = {area.id for area in AREAS if area.hand_siren}
    life = month(True, 99)
    for area in AREAS:
        life.press(Press.HAND_SIREN, area.id)
        life.wait(100)
    assert {siren.area for siren in life.all(SirenOn)} == allowed
