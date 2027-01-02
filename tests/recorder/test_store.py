"""The ring on the card: order, ceilings, faults set aside, a full card, and what a power cut leaves behind."""

import json
import os
import random
import subprocess
import sys
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from mcap.reader import make_reader

from hexodus_robot.messages.http import LEAST_FREE
from hexodus_robot.paths import TREE
from hexodus_robot.recorder import store as module
from hexodus_robot.recorder.store import Item, Store

SCHEMAS = {t: (t, b'{"type":"object"}') for t in ("/hello", "/state", "/event")}


class Clock:
    """The robot's clock and the time of day, which may jump."""

    def __init__(self) -> None:
        self.now, self.day = 50.0, 1_800_000_000.0

    def wall(self) -> float:
        return self.day + self.now


@pytest.fixture
def clock() -> Clock:
    return Clock()


type Make = Callable[..., Store]


@pytest.fixture
def make(tmp_path: Path, clock: Clock) -> Iterator[Make]:
    built: list[Store] = []

    def build(keep: int = 1 << 30, free: int = 10 * LEAST_FREE) -> Store:
        store = Store(tmp_path, keep, SCHEMAS, wall=clock.wall, free=lambda _: free)
        store.start()
        built.append(store)
        return store

    yield build
    for store in built:
        store.close()


def run(store: Store, clock: Clock, seconds: float, size: int = 0) -> None:
    """State twice a second, written every two seconds. `size`: bytes that cannot be compressed."""
    for _ in range(int(seconds / 2)):
        items: list[Item] = []
        for _ in range(4):
            clock.now += 0.5
            filler = random.randbytes(size // 2).hex()
            items.append(Item("/state", clock.now, json.dumps({"now": clock.now, "x": filler}).encode()))
        store.write(items, clock.now)


def times(path: Path) -> list[float]:
    with path.open("rb") as file:
        return [json.loads(m.data)["now"] for _, c, m in make_reader(file).iter_messages() if c.topic == "/state"]


def ring(folder: Path) -> list[Path]:
    return sorted(folder.glob("*.mcap"))


def test_every_message_is_in_the_ring_once_and_in_order(tmp_path: Path, make: Make, clock: Clock) -> None:
    store = make()
    store.head(Item("/hello", clock.now, b'{"boot":"b"}'))
    run(store, clock, 100)
    clock.day += 5 * 365 * 86400  # the clock is set
    run(store, clock, 100)
    clock.day -= 10 * 365 * 86400
    run(store, clock, 100)
    store.close()
    files = ring(tmp_path)
    assert 5 <= len(files) <= 6
    assert [t for f in files for t in times(f)] == [50.5 + n / 2 for n in range(600)]
    for path in files:
        with path.open("rb") as file:
            reader = make_reader(file)
            first = next(reader.iter_messages(log_time_order=False))
            assert first[2].data == b'{"boot":"b"}'  # each can be read alone
            summary = reader.get_summary()
            assert summary
            assert summary.chunk_indexes
            assert summary.statistics
            span = summary.statistics.message_end_time - summary.statistics.message_start_time
            assert span < 65e9  # a clock that is set does not tear a file apart


def test_the_reader_of_the_how_to(tmp_path: Path, make: Make, clock: Clock) -> None:
    store = make()
    store.head(Item("/hello", clock.now, b'{"joints":["a","b"]}'))
    store.write([Item("/state", clock.now, b'{"now":50.0,"status":"ready","measured":[0.5,null]}')], clock.now)
    store.close()
    [path] = ring(tmp_path)
    with path.open("rb") as file:
        found = {m.name: m.metadata for m in make_reader(file).iter_metadata()}
    assert found["hexodus"] == {"format": "1"}
    assert float(found["clock"]["offset"]) == clock.day
    text = (TREE / "docs/how-to/recordings.md").read_text(encoding="ascii")
    program = text.split("```python\n")[1].split("```")[0]
    done = subprocess.run([sys.executable, "-c", program, path], capture_output=True, text=True, check=True)
    assert done.stdout == "2027-01-15 08:00:50 ready {'a': 0.5, 'b': None}\n"


def test_a_file_is_completed_when_nothing_follows(tmp_path: Path, make: Make, clock: Clock) -> None:
    store = make()
    store.write([Item("/event", clock.now, b"{}")], clock.now)
    clock.now += 61
    store.write([], clock.now)
    with ring(tmp_path)[0].open("rb") as file:
        assert make_reader(file).get_summary()


def test_the_oldest_go_first(tmp_path: Path, make: Make, clock: Clock) -> None:
    store = make(keep=1_000_000)
    run(store, clock, 1200, size=1000)  # about 70 KB a minute
    store.close()
    files = ring(tmp_path)
    assert 10 <= len(files) <= 16  # of 20
    assert sum(f.stat().st_size for f in files) < 1_200_000
    assert times(files[-1])[-1] == clock.now


def test_faults_are_set_aside_and_outlive_the_ring(tmp_path: Path, make: Make, clock: Clock) -> None:
    store = make(keep=2_000_000)
    run(store, clock, 1000)
    fault = clock.now
    store.set_aside("joint_blocked", clock.now)
    clock.now += 1
    store.set_aside("walking_silent", clock.now)  # belongs to the same fault
    run(store, clock, 400, size=5000)
    [folder] = (tmp_path / "faults").iterdir()
    assert folder.name.endswith("-joint_blocked")
    kept = [t for f in sorted(folder.glob("*.mcap")) for t in times(f)]
    assert kept[0] <= fault - 600
    assert kept[0] >= fault - 700
    assert kept[-1] >= fault
    assert kept == sorted(kept)
    assert not {f.name for f in folder.iterdir()} <= {f.name for f in ring(tmp_path)}


def test_what_follows_a_fault_is_kept_though_a_new_file_begins(tmp_path: Path, make: Make, clock: Clock) -> None:
    store = make()
    run(store, clock, 58)
    store.set_aside("tilted", clock.now)
    fault = clock.now
    run(store, clock, 20)
    store.close()
    kept = [t for f in sorted((tmp_path / "faults").glob("*/*.mcap")) for t in times(f)]
    assert kept[-1] >= fault + 10


def test_at_most_five_faults(tmp_path: Path, make: Make, clock: Clock) -> None:
    store = make()
    for n in range(7):
        run(store, clock, 20)
        store.set_aside(f"fault_{n}", clock.now)
    names = sorted(p.name.rsplit("-", 1)[1] for p in (tmp_path / "faults").iterdir())
    assert names == ["fault_2", "fault_3", "fault_4", "fault_5", "fault_6"]


def test_a_fault_that_a_power_cut_left_empty_takes_no_place(tmp_path: Path, make: Make, clock: Clock) -> None:
    """The power went between the folder and the first file in it. Those minutes are still in the ring."""
    store = make()
    run(store, clock, 20)
    store.set_aside("tilted", clock.now)
    store.close()
    empty = tmp_path / "faults/00000009-20270101T110211Z-joint_blocked"
    other = tmp_path / "faults/mine"
    for folder in (empty, other):
        folder.mkdir()
    make()
    assert not empty.exists() and other.exists() and len(list((tmp_path / "faults").glob("*-tilted/*.mcap"))) == 1


def test_words_of_a_program_do_not_become_a_path(tmp_path: Path, make: Make, clock: Clock) -> None:
    store = make()
    run(store, clock, 4)
    store.set_aside("../../etc/x", clock.now)
    assert [p.name[-6:] for p in (tmp_path / "faults").iterdir()] == ["-fault"]


def test_a_full_card(tmp_path: Path, make: Make, clock: Clock) -> None:
    store = make(free=LEAST_FREE - 1)
    run(store, clock, 10)
    assert ring(tmp_path) == []


def _card(folder: Path, clock: Clock, keep: int, size: int) -> tuple[Store, Callable[[], int]]:
    """A card with `size` bytes above those that stay free. All that lies in the folder takes from them."""

    def free(_: Path) -> int:
        files = {about.st_ino: about.st_size for p in folder.rglob("*") if p.is_file() and (about := p.stat())}
        return LEAST_FREE + size - sum(files.values())

    store = Store(folder, keep, SCHEMAS, wall=clock.wall, free=free)
    store.start()
    return store, lambda: free(folder)


@pytest.mark.parametrize("pictures", [True, False])
def test_the_ring_goes_on_when_the_card_is_full(
    tmp_path: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch, pictures: bool
) -> None:
    """Full of pictures, and smaller than what the settings allow the ring to take."""
    minute = 100_000  # bytes, and about half of that on the card
    monkeypatch.setattr(module, "NEXT", 4 * minute)
    keep = 4 * minute if pictures else 100 * minute
    store, free = _card(tmp_path, clock, keep, size=13 * minute)
    run(store, clock, 60 * 6, size=minute // 120)
    if pictures:
        while store.room() > 0:
            with (tmp_path / "picture").open("ab") as file:
                file.write(bytes(min(store.room(), 1 << 15)))
    for _ in range(15):
        run(store, clock, 60, size=minute // 120)
        store.close()
        assert times(ring(tmp_path)[-1])[-1] == clock.now
        assert free() >= LEAST_FREE - minute
        assert len(ring(tmp_path)) >= 3
    assert store.room() <= 0


def test_old_minutes_stay_when_giving_them_up_would_not_help(tmp_path: Path, make: Make, clock: Clock) -> None:
    store = make()
    run(store, clock, 200, size=1000)
    store.close()
    before = ring(tmp_path)
    make(free=LEAST_FREE - 1)
    run(make(free=LEAST_FREE - 1), clock, 200, size=1000)
    assert ring(tmp_path) == before


def test_a_card_that_fails(tmp_path: Path, make: Make, clock: Clock, monkeypatch: pytest.MonkeyPatch) -> None:
    store = make()
    run(store, clock, 10)
    with monkeypatch.context() as patch:

        def fail(_: int) -> None:
            raise OSError(28, "No space left on device")

        patch.setattr(os, "fsync", fail)
        run(store, clock, 10)
    before = len(ring(tmp_path))
    run(store, clock, 100)
    store.close()
    assert len(ring(tmp_path)) > before
    assert times(ring(tmp_path)[-1])[-1] == clock.now


@pytest.mark.parametrize("damage", ["cut", "zeros", "garbage", "nothing cut", "empty", "all zeros"])
def test_after_a_power_cut(tmp_path: Path, make: Make, clock: Clock, damage: str) -> None:
    store = make()
    run(store, clock, 100)
    store.set_aside("board_silent", clock.now)
    path = ring(tmp_path)[-1]  # open, without an end
    whole = path.read_bytes()
    match damage:
        case "cut":
            os.truncate(path, len(whole) - 150)
        case "zeros":
            with path.open("r+b") as file:
                file.seek(len(whole) - 150)
                file.write(bytes(4096))
        case "garbage":
            with path.open("ab") as file:
                file.write(random.Random(1).randbytes(3000))
        case "empty":
            os.truncate(path, 0)
        case "all zeros":
            path.write_bytes(bytes(len(whole)))
        case _:
            pass
    (tmp_path / "00000009-x.part").write_bytes(b"half")
    again = make()  # the program starts anew; the old one is dead
    [folder] = (tmp_path / "faults").iterdir()
    if damage in ("empty", "all zeros"):
        assert not path.exists()
        assert not (folder / path.name).exists()
    else:
        saved = times(path)
        assert saved[0] == 112.5
        assert saved[-1] >= clock.now - 2  # at most the last two seconds are lost
        assert (folder / path.name).samefile(path)
    assert not list(tmp_path.rglob("*.part"))
    run(again, clock, 10)
    again.close()
    assert times(ring(tmp_path)[-1])[-1] == clock.now
    assert len({p.name[:8] for p in ring(tmp_path)}) == len(ring(tmp_path))


def test_a_damaged_file_that_only_a_fault_still_holds(tmp_path: Path, make: Make, clock: Clock) -> None:
    store = make()
    run(store, clock, 20)
    store.set_aside("tilted", clock.now)
    ring(tmp_path)[0].unlink()
    make()
    [path] = (tmp_path / "faults").glob("*/*.mcap")
    assert times(path)[-1] == clock.now


def fault_names(folder: Path) -> list[str]:
    return sorted(p.name.rsplit("-", 1)[1] for p in (folder / "faults").iterdir() if p.is_dir())


def test_a_failed_repair_neither_stops_the_others_nor_the_order(
    tmp_path: Path, make: Make, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = make()
    run(store, clock, 300)
    store.close()
    files = ring(tmp_path)
    for path in files[1:3]:
        os.truncate(path, path.stat().st_size - 150)
    real = os.fsync
    calls = iter([True])

    def once(fd: int) -> None:
        if next(calls, False):
            raise OSError(28, "No space left on device")
        real(fd)

    monkeypatch.setattr(os, "fsync", once)
    again = make()
    assert times(files[2])[-1] > times(files[2])[0]  # the second one was repaired
    assert not list(tmp_path.rglob("*.part"))
    run(again, clock, 10)
    again.close()
    assert ring(tmp_path)[:-1] == files  # what is new comes last
    assert times(ring(tmp_path)[-1])[-1] == clock.now
    make()
    assert times(files[1])  # and the first at the next start


def test_the_first_name_is_above_all_others_though_nothing_could_be_done_at_start(
    tmp_path: Path, clock: Clock, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "00000041-20260101T000000Z.mcap").write_bytes(b"")
    store = Store(tmp_path, 1 << 30, SCHEMAS, wall=clock.wall, free=lambda _: 10 * LEAST_FREE)
    with monkeypatch.context() as patch:

        def fail(*_: object, **__: object) -> None:
            raise OSError(5, "Input/output error")

        patch.setattr(Path, "mkdir", fail)
        patch.setattr(Path, "unlink", fail)
        store.start()
    clock.now += 61
    run(store, clock, 4)
    store.close()
    assert ring(tmp_path)[-1].name.startswith("00000042-")


def test_whether_it_was_written_is_said(make: Make, clock: Clock) -> None:
    item = Item("/event", clock.now, b"{}")
    assert make().write([item], clock.now) is True
    assert make(free=LEAST_FREE - 1).write([item], clock.now) is False


@pytest.mark.parametrize("trouble", ["no hard links", "a stray file", "the folder is gone"])
def test_trouble_with_a_fault_does_not_stop_the_recording(
    tmp_path: Path, make: Make, clock: Clock, monkeypatch: pytest.MonkeyPatch, trouble: str
) -> None:
    store = make()
    faults = tmp_path / "faults"
    (faults / "0-a stray file").write_text("mine")
    for n in range(6 if trouble == "a stray file" else 1):
        run(store, clock, 20)
        store.set_aside(f"old_{n}", clock.now)
    run(store, clock, 20)
    if trouble == "no hard links":

        def refuse(*_: object) -> None:
            raise OSError(1, "Operation not permitted")

        monkeypatch.setattr(Path, "hardlink_to", refuse)
    store.set_aside("new", clock.now)
    if trouble == "the folder is gone":
        for path in faults.glob("*-new/*"):
            path.unlink()
        next(faults.glob("*-new")).rmdir()
        store.close()  # so that a new file begins while the fault is fresh
    before = clock.now
    run(store, clock, 20)
    store.close()
    kept = [t for f in ring(tmp_path) for t in times(f)]
    assert [t for t in kept if t > before] == [before + 0.5 + n / 2 for n in range(40)]
    assert (faults / "0-a stray file").read_text() == "mine"
    expected = {"a stray file": ["new", "old_2", "old_3", "old_4", "old_5"]}
    assert fault_names(tmp_path) == expected.get(trouble, ["old_0"])


@pytest.mark.parametrize("place", ["in a chunk", "in a length"])
def test_damage_in_the_middle_costs_what_is_damaged(tmp_path: Path, make: Make, clock: Clock, place: str) -> None:
    store = make()
    run(store, clock, 40)  # 20 portions of 4
    path = ring(tmp_path)[0]
    data = bytearray(path.read_bytes())
    chunks = [n for n in range(len(data) - 30) if data[n] == 6 and b"zstd" in data[n + 9 : n + 60]]
    fifth = chunks[-15]
    data[fifth + (80 if place == "in a chunk" else 7)] ^= 0xFF
    path.write_bytes(data)
    make()
    saved = times(path)
    before = [50.5 + n / 2 for n in range(20)]
    assert saved == before + ([60.5 + 2 + n / 2 for n in range(56)] if place == "in a chunk" else [])
