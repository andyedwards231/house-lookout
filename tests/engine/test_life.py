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
MONTHS = 12
DAYS = 30


class Life(Home):
    def __init__(self, villa: bool, seed: int, pets: bool = False, **config) -> None:
        self.villa = villa
        self.has_pets = pets
        self.ignores = 0.0  # How many spoken countdowns at Night nobody answers.
        self.mistakes = 3 if pets else 0  # A month while they're out, near enough.
        self.outings: list[tuple[float, float, str]] = []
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
            if rng.random() < 0.3:  # Someone else is already upstairs.
                self.landing(bed - 400 + rng.uniform(0, 160))
            back = self.out_and_back(bed - 370)
            self.walk(back + 2)
        self.walk(bed - 100)
        self.landing(bed)
        self.at(day + 22.5 * HOUR if self.villa else bed - 20, self.turn, NIGHT, self.villa)

        # Out again with Night on: something forgotten, or a smoke.
        if rng.random() < 0.2:
            t = bed + rng.uniform(700, 2400)
            self.landing(t)
            self.walk(t + 25)
            back = self.out_and_back(t + 60)
            self.walk(back + 2)
            self.landing(back + 120)

        # A glass of water, and someone turning over in bed.
        if rng.random() < 0.4:
            water = day + 24 * HOUR + rng.uniform(0.3, 4.5) * HOUR
            self.landing(water)
            self.walk(water + 25)
            self.landing(water + 120)
        for _ in range(3):
            self.landing(day + 24 * HOUR + rng.uniform(0.2, 4.8) * HOUR)

    def out_and_back(self, t: float) -> float:
        """The bins, or now and then a long chat. Sometimes the door is left open, or they
        come back in another way. Gives the time they're back."""
        rng = self.rng
        long = rng.random() < 0.15
        back = t + (rng.uniform(620, 1800) if long else rng.uniform(30, 240))
        self.sees(t + 2, "garden", rng.uniform(20, 100), True)
        kind = rng.random()
        way = "left open" if kind < 0.15 else "another door" if kind > 0.9 else "same door"
        self.outings.append((t, back, way))
        if way == "left open":
            self.door(t, "back", back - t + 5)
        else:
            self.door(t, "back")
            self.door(back, "front" if way == "another door" else "back")
        return back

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
        if rng.random() < self.mistakes / 15:  # A camera takes the cat for a person.
            t = day + rng.uniform(9, 18) * HOUR
            self.sees(t, "hall", rng.uniform(2, 20), True)
            self.sees(t + 1, "hall", 15, False)
            if rng.random() < 0.5:
                self.sees(t + 15, "lounge", 10, False)
            if rng.random() < 1 / 3:  # And again, before it wanders off.
                self.sees(t + rng.uniform(25, 120), "hall", 4, True)
        t = day + 11 * HOUR
        while t < day + 11.75 * HOUR:
            self.sees(t, rng.choice(("hall", "lounge")), rng.uniform(5, 20), False)
            t += rng.uniform(20, 60)


def month(villa: bool, seed: int, pets: bool = False, ignores: float = 0, no_phone=False) -> Life:
    life = Life(villa, seed, pets)
    life.ignores = ignores
    life.no_phone = no_phone
    life.live(DAYS)
    life.run(DAYS * DAY)
    return life


HOMES = {
    "villa": (True, False),
    "villa with pets": (True, True),
    "terrace": (False, False),
    "terrace with pets": (False, True),
}


@pytest.mark.parametrize("home", HOMES)
def test_ordinary_life_never_sounds_a_siren(home):
    villa, pets = HOMES[home]
    urgent: Counter = Counter()
    quiet: Counter = Counter()
    for seed in range(MONTHS):
        life = month(villa, seed, pets)
        assert not life.all(SirenOn), sequence(life)
        tells = life.all(Tell)
        assert {"entry", "lingering"} <= {tell.key for tell in tells}
        urgent.update(tell.key for tell in tells if tell.urgent)
        quiet.update(tell.key for tell in tells if not tell.urgent)
    each = {key: round(count / MONTHS, 2) for key, count in urgent.items()}
    print(f"\n{home}, urgent alerts a month: {urgent.total() / MONTHS:.1f}", each)
    print("not urgent:", {key: round(n / MONTHS, 1) for key, n in quiet.items()})
    assert (urgent.total() - urgent["one_sign"]) / MONTHS <= 3.5
    mistakes = 3.5 if pets else 0  # A cat taken for a person is told, but never sounds.
    assert urgent["warning"] == 0 and urgent["one_sign"] / MONTHS <= mistakes + 0.2


@pytest.mark.parametrize("home", HOMES)
@pytest.mark.parametrize("no_phone", [False, True])
def test_when_nobody_answers_at_night(home, no_phone):
    """Sirens with only residents home. Always after a spoken countdown and a spoken warning."""
    sirens: Counter = Counter()
    for seed in range(6):
        life = month(*HOMES[home][:1], seed, HOMES[home][1], 0 if no_phone else 1 / 3, no_phone)
        for when in life.times(SirenOn):
            tells = [(t, a.key) for t, a in life.log if isinstance(a, Tell) and when - 130 <= t]
            before = [key for t, key in tells if t < when]
            assert "entry" in before and "warning" in before, sequence(life)
            [(out, back, way)] = [
                each for each in life.outings if each[0] - 20 <= when <= each[1] + 200
            ]
            if when < back:
                way = "going out"  # Downstairs, as someone else moved upstairs.
            elif back - out > 600:
                way = "over 10 minutes"
            sirens[way] += 1
    print(f"\n{home}, {'no phone' if no_phone else '1 in 3 ignored'}:", dict(sirens), "in 6 months")
    assert set(sirens) <= {"over 10 minutes", "another door", "going out"}


def sequence(life: Life) -> str:
    """What led to the first siren."""
    when = life.times(SirenOn)[0]
    lines = [f"{t - when:8.1f} {a}" for t, a in life.log if when - 400 <= t <= when]
    return f"day {when // DAY}, {when % DAY / HOUR:.2f} h\n" + "\n".join(lines)


# ---------- Break-ins ----------


def quiet_house(villa: bool, seed: int, mode: Mode, pets: bool = False) -> Life:
    """Some days of ordinary life, then nobody about: asleep or out."""
    life = Life(villa, seed, pets)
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
    inside = "doors" if not villa and mode is NIGHT else "watching"
    assert life.view["inside"] == inside and life.level == "quiet"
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


def before_bed_again(life: Life) -> None:
    """Down for water, and only just back upstairs, with the hall still seeing them."""
    t = life.t
    life.landing(t)
    life.walk(t + 10, True)
    life.run(t + 120)
    life.send(Seen("hall", "hall_person", True, True))
    life.wait(5)
    life.send(Upstairs(True, "landing"))
    life.wait(5)
    life.send(Seen("hall", "hall_person", False, True))
    life.log.clear()


def nothing(life: Life) -> None:
    pass


BEFORE = [nothing, before_hold, before_restart, before_loitering]


def caught(life: Life, within: float, start: float) -> None:
    if not life.villa and life.view["mode"] == "night":
        within += 30  # It may be a resident, so there's a warning first.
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


@pytest.mark.parametrize("before", [nothing, before_hold, before_restart])
@pytest.mark.parametrize("mode", [NIGHT, AWAY])
@pytest.mark.parametrize("villa", [False, True], ids=["terrace", "villa"])
def test_forced_door_with_pets_is_caught_without_seeing_a_person(villa, mode, before):
    for seed in range(3):
        for pause in (3, 46, 200):
            life = quiet_house(villa, seed, mode, pets=True)
            before(life)
            start = life.t
            life.door(start, "back", 5)
            life.sees(start + pause, "hall", 10, False)
            life.run(start + 1500)
            caught(life, max(45, pause), start)


def test_forced_door_just_after_a_resident_goes_back_up_is_caught():
    for seed in range(4):
        for pause in (0, 20, 50):
            life = quiet_house(True, seed, NIGHT)
            before_bed_again(life)
            start = life.t + pause
            life.door(start, "back", 5)
            life.sees(start + 10, "hall", 10, True)
            life.run(start + 1500)
            caught(life, 75, start)  # With a warning first: a resident was near.


@pytest.mark.parametrize("sleeping", [True, False])
def test_window_entry_after_one_sign_is_caught(sleeping):
    """Asleep, it ends in sirens. Awake, the resident is asked, and can sound them."""
    life = quiet_house(True, 2, NIGHT)
    start = life.t
    life.sees(start, "lounge", 5, True)
    if not sleeping:
        life.landing(start + 20)
    life.sees(start + 60, "hall", 5, True)
    life.run(start + 70)
    if sleeping:
        life.run(start + 1500)
        caught(life, 90, start)
        return
    assert life.tell("more_inside").urgent and life.view["incident"]["can_sound"]
    life.press(Press.SOUND_AGAIN)
    assert life.level == "break_in" and len(life.all(SirenOn)) == 1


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
            if not villa and mode is NIGHT:  # As the rules say: only doors count there.
                assert not life.all(SirenOn) and "one_sign" not in life.tells
                continue
            caught(life, pause + 30, start)
            assert life.tell("one_sign").urgent


@pytest.mark.parametrize("mode", [NIGHT, AWAY])
def test_window_entry_with_pets_and_no_person_seen_is_told(mode):
    """As the rules say: with movers, movement alone is told quietly and never sounds."""
    life = quiet_house(True, 1, mode, pets=True)
    life.sees(life.t, "lounge", 2, False)
    life.sees(life.t + 20, "hall", 10, False)
    life.run(life.t + 1500)
    assert life.tells == ["pet_or_person"] and not life.all(SirenOn)


@pytest.mark.parametrize("mode", [NIGHT, AWAY])
def test_window_entry_with_pets_sounds_when_two_devices_see_a_person(mode):
    for second in (True, False):
        life = quiet_house(True, 1, mode, pets=True)
        start = life.t
        life.sees(start, "lounge", 5, True)
        life.sees(start + 20, "hall", 5, second)
        life.run(start + 1500)
        assert life.tell("one_sign").urgent
        if second:
            caught(life, 50, start)
        else:  # It may be a pet that one camera takes for a person.
            assert not life.all(SirenOn)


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


def test_forced_door_just_after_a_resident_was_downstairs_is_told_quietly():
    """As the rules say, and worth knowing: taken for them, unless they were seen going up."""
    life = quiet_house(True, 1, NIGHT)
    life.landing(life.t)
    life.walk(life.t + 5, True)
    life.run(life.t + 100)
    life.log.clear()
    life.door(life.t, "back")
    life.sees(life.t + 5, "hall", 10, True)
    life.run(life.t + 1500)
    assert life.tells == ["went_out"]


@pytest.mark.parametrize("comes_down", [30, 200])
def test_going_down_to_look_at_a_door_with_no_code_is_warned_first(comes_down):
    for answers in (True, False):
        life = quiet_house(True, 1, NIGHT)
        life.someone_in = answers
        life.answers = lambda tell: tell.key == "warning"
        life.door(life.t, "back")
        life.landing(life.t + comes_down - 10)
        life.sees(life.t + comes_down, "hall", 10, True)
        life.run(life.t + 1500)
        assert life.tell("warning").params["after_door"]
        assert len(life.all(SirenOn)) == (0 if answers else 1)


@pytest.mark.parametrize("out, sirens", [(119, 0), (121, 1)])
def test_leaving_after_away_is_turned_on(out, sirens):
    """Slower than two minutes, with no code, still sounds."""
    life = Life(True, 1)
    life.mode(AWAY)
    life.someone_in = False
    life.door(out, "front")
    life.sees(out + 3, "hall", 5, True)
    life.run(500)
    assert len(life.all(SirenOn)) == sirens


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
