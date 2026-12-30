"""The ring on the card: order, ceilings, faults set aside, a full card, and what a power cut leaves behind."""

import json
import os
import random
from collections.abc import Callable, Iterator
from pathlib import Path

import pytest
from mcap.reader import make_reader

from rospider_os.recorder.store import FREE, Item, Store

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

    def build(keep: int = 1 << 30, free: int = 10 * FREE) -> Store:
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


def test_words_of_a_program_do_not_become_a_path(tmp_path: Path, make: Make, clock: Clock) -> None:
    store = make()
    run(store, clock, 4)
    store.set_aside("../../etc/x", clock.now)
    assert [p.name[-6:] for p in (tmp_path / "faults").iterdir()] == ["-fault"]


def test_a_full_card(tmp_path: Path, make: Make, clock: Clock) -> None:
    store = make(free=FREE - 1)
    run(store, clock, 10)
    assert ring(tmp_path) == []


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
