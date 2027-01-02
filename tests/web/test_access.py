"""Password, signed-in browsers and keys, without a server."""

import asyncio
import base64
import hashlib
import json
import stat
import time
from contextlib import suppress
from pathlib import Path
from typing import Any

import pytest
from starlette.requests import HTTPConnection
from tests.web.fakes import KEY, PASSWORD

from hexodus.wire import clock
from hexodus.wire.messages import Refusal
from hexodus_robot.web import access as module
from hexodus_robot.web.access import COOKIE, Access, hash_password, password_fits


def _asks(**headers: str) -> HTTPConnection:
    pairs = [(name.encode(), value.encode()) for name, value in headers.items()]
    return HTTPConnection({"type": "http", "headers": pairs})


def _browser(cookie: str) -> HTTPConnection:
    return _asks(cookie=f"{COOKIE}={cookie}")


def test_password_line_is_the_one_of_the_setup_service(password_line: str) -> None:
    """Section 13.3: scrypt$16384$8$5$SALT$HASH."""
    name, n, r, p, salt, found = password_line.split("$")
    assert (name, n, r, p) == ("scrypt", "16384", "8", "5")
    raw = base64.b64decode(salt), base64.b64decode(found)
    assert (len(raw[0]), len(raw[1])) == (16, 32)
    assert hashlib.scrypt(PASSWORD.encode(), salt=raw[0], n=16384, r=8, p=5, maxmem=2**26, dklen=32) == raw[1]
    assert password_fits(PASSWORD, password_line)
    assert not password_fits(PASSWORD + "x", password_line)
    assert hash_password(PASSWORD) != password_line


@pytest.mark.parametrize("line", ["", "x", "md5$1$1$1$AAAA$AAAA", "scrypt$16384$8$5$?$?", "scrypt$3$8$5$AAAA$AAAA"])
def test_a_damaged_password_file_lets_nobody_in(line: str) -> None:
    assert not password_fits("", line)


async def test_sign_in_is_kept_over_a_restart(secrets: Path) -> None:
    cookie = await Access(secrets).sign_in("192.168.1.2", PASSWORD, "Desktop")
    again = Access(secrets)
    who = again.identify(_browser(cookie))
    assert who and (who.kind, who.name) == ("page", "Desktop")
    assert again.identify(_browser(cookie + "x")) is None
    file = secrets / "sessions.json"
    assert cookie not in file.read_text() and stat.S_IMODE(file.stat().st_mode) == 0o600
    await again.sign_out(who.browser)
    assert again.identify(_browser(cookie)) is None and Access(secrets).identify(_browser(cookie)) is None


async def test_a_stored_sign_out_is_not_called_lost_because_another_browser_asked(
    secrets: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    access = Access(secrets)
    laptop, phone = [await access.sign_in("", PASSWORD, name) for name in ("Laptop", "Phone")]
    who = access.identify(_browser(laptop))
    assert who
    write = module.files.write

    def meanwhile(*given: Any) -> None:
        monkeypatch.setattr(access, "_today", lambda: 2 * module.DAY)  # the first time today that the phone asks
        assert access.identify(_browser(phone))
        write(*given)

    monkeypatch.setattr(module.files, "write", meanwhile)
    await access.sign_out(who.browser)
    assert who.browser not in json.loads((secrets / "sessions.json").read_text())["browsers"]


async def test_two_computers_of_one_kind_get_two_names(secrets: Path) -> None:
    access = Access(secrets)
    first, second, third = [await access.sign_in("", PASSWORD, "Linux computer") for _ in range(3)]

    def name(cookie: str) -> str:
        who = access.identify(_browser(cookie))
        assert who
        return who.name

    assert [name(c) for c in (first, second, third)] == ["Linux computer", "Linux computer 2", "Linux computer 3"]
    who = access.identify(_browser(second))
    assert who
    again = await access.sign_in("", PASSWORD, "Linux computer", who.browser)  # the same browser keeps its number
    assert name(again) == "Linux computer 2"
    who = access.identify(_browser(third))
    assert who
    for wanted, given in (("L" * 40, "L" * 40), ("Linux computer", "Linux computer 3")):
        await access.rename(who, wanted)
        assert name(third) == given
    await access.rename(who, "L" * 40)
    long = await access.sign_in("", PASSWORD, "L" * 40)
    assert name(long) == "L" * 36 + " 2"


async def test_keys(secrets: Path) -> None:
    access = Access(secrets)
    who = access.identify(_asks(authorization=f"Bearer {KEY}"))
    assert who and who.kind == "program"
    for wrong in (f"Bearer {KEY}x", f"Basic {KEY}", "Bearer", "Bearer ", KEY):
        assert access.identify(_asks(authorization=wrong)) is None
    new = await access.new_key("Laptop")
    for key in (KEY, new):
        assert access.identify(_asks(authorization=f"Bearer {key}"))
        assert Access(secrets).identify(_asks(authorization=f"Bearer {key}"))
    assert new not in (secrets / "keys.json").read_text()


def _works(access: Access, key: str) -> bool:
    return access.identify(_asks(authorization=f"Bearer {key}")) is not None


async def test_a_key_that_was_deleted_never_comes_back(secrets: Path) -> None:
    access = Access(secrets)
    laptop = await access.new_key("Laptop")
    first, second = access.keys(set())
    assert (first.name, second.name) == ("Programs", "Laptop")
    await access.delete_key(first.id)
    for now in (access, Access(secrets)):
        assert (_works(now, KEY), _works(now, laptop)) == (False, True)
    await access.delete_key(second.id)
    assert not _works(access, laptop) and not Access(secrets).keys(set())


async def test_the_older_release_ran_again_and_made_another_key(secrets: Path) -> None:
    access = Access(secrets)
    laptop = await access.new_key("Laptop")
    (secrets / "program-key").write_text(hashlib.sha256(b"made there").hexdigest())
    after = Access(secrets)
    assert (_works(after, "made there"), _works(after, KEY), _works(after, laptop)) == (True, False, True)


async def test_when_a_key_was_made_and_last_used(secrets: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    passed = clock.now()
    monkeypatch.setattr(module, "clock_set", lambda: True)
    monkeypatch.setattr(time, "time", lambda: 1.8e9)
    monkeypatch.setattr(clock, "now", lambda: passed)
    access = Access(secrets)
    key = await access.new_key("Laptop")
    assert [(k.created, k.used) for k in access.keys(set())] == [(None, None), ("2027-01-15T08:00:00Z", None)]
    passed += 7200
    assert _works(access, key)
    await access.tidy(set(), set())
    assert Access(secrets).keys(set())[1].used == "2027-01-15T10:00:00Z", "stored"
    written = (secrets / "keys.json").stat().st_mtime_ns
    passed += 600
    assert _works(access, key) and access.keys(set())[1].used == "2027-01-15T10:10:00Z"
    await access.tidy(set(), set())
    assert (secrets / "keys.json").stat().st_mtime_ns == written, "the card is spared"
    passed += 7200
    assert access.keys({hashlib.sha256(key.encode()).hexdigest()})[1].used == "2027-01-15T12:10:00Z", "in use now"


async def test_without_files_nobody_gets_in(folders: Path) -> None:
    access = Access(folders / "etc/secrets/web")
    with pytest.raises(Refusal, match="No password is set"):
        await access.sign_in("", "", "x")
    empty_hash = hashlib.sha256(b"").hexdigest()
    assert access.identify(_asks(authorization="Bearer ")) is None
    assert access.identify(_asks(authorization=f"Bearer {empty_hash}")) is None


async def test_ten_tries_a_minute_for_each_address(secrets: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def quick(given: str, _: str) -> bool:
        return given == PASSWORD

    monkeypatch.setattr(module, "password_fits", quick)
    access = Access(secrets)
    for _ in range(10):
        with pytest.raises(Refusal, match="Wrong password"):
            await access.sign_in("192.168.1.66", "guess", "x")
    with pytest.raises(Refusal, match="Too many tries"):
        await access.sign_in("192.168.1.66", PASSWORD, "x")
    await access.sign_in("192.168.1.2", PASSWORD, "x")  # the owner's computer is not slowed
    for i in range(10):
        with pytest.raises(Refusal, match="Wrong password"):
            await access.sign_in(f"2001:db8::{i}", "guess", "x")
    with pytest.raises(Refusal, match="Too many tries"):
        await access.sign_in("2001:db8::ffff", "guess", "x")  # the same network
    monkeypatch.setattr(module, "own_networks", lambda: {"fe80::/64", "2001:db8:1:2::/64"})
    for home in ("fe80::{}%wlan0", "2001:db8:1:2::{}"):  # a guest in the owner's home does not keep the owner out
        for _ in range(10):
            with pytest.raises(Refusal, match="Wrong password"):
                await access.sign_in(home.format("bad"), "guess", "x")
        with pytest.raises(Refusal, match="Too many tries"):
            await access.sign_in(home.format("bad"), PASSWORD, "x")
        await access.sign_in(home.format("1"), PASSWORD, "x")


async def test_a_flood_of_guesses_from_many_addresses_does_not_keep_the_owner_out(
    secrets: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Checks are done one at a time in the order in which they came, and only those count as tries."""
    checked: list[str] = []

    def quick(given: str, _: str) -> bool:
        checked.append(given)
        return given == PASSWORD

    monkeypatch.setattr(module, "password_fits", quick)
    access = Access(secrets)
    guesses = [asyncio.create_task(access.sign_in(f"10.0.0.{i}", f"guess {i}", "x")) for i in range(100)]
    owner = asyncio.create_task(access.sign_in("192.168.1.2", PASSWORD, "Desktop"))
    late = [asyncio.create_task(access.sign_in(f"10.9.8.{i}", "late", "x")) for i in range(100)]
    assert await owner
    assert checked[:101] == [*(f"guess {i}" for i in range(100)), PASSWORD]
    found = await asyncio.gather(*guesses, *late, return_exceptions=True)
    assert all(isinstance(one, Refusal) and one.text == "Wrong password." for one in found)


async def test_a_password_is_not_checked_for_somebody_who_has_gone(
    secrets: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Else requests that are sent and given up at once would hold up the owner, and use up his tries."""
    checked: list[str] = []

    def quick(given: str, _: str) -> bool:
        checked.append(given)
        return given == PASSWORD

    async def gone() -> bool:
        return True

    monkeypatch.setattr(module, "password_fits", quick)
    access = Access(secrets)
    for _ in range(20):
        with pytest.raises(Refusal, match="busy"):
            await access.sign_in("192.168.1.2", PASSWORD, "x", gone=gone)
    assert not checked
    assert await access.sign_in("192.168.1.2", PASSWORD, "x")


async def test_new_password_signs_out_the_others(secrets: Path) -> None:
    access = Access(secrets)
    mine, other = [await access.sign_in("", PASSWORD, name) for name in ("Desktop", "Laptop")]
    who = access.identify(_browser(mine))
    assert who
    with pytest.raises(Refusal, match="not_allowed: Wrong"):
        await access.change_password(who, "wrong", "another long password")
    await access.change_password(who, PASSWORD, "another long password")
    for now in (access, Access(secrets)):
        assert now.identify(_browser(mine)) and not now.identify(_browser(other))
    with pytest.raises(Refusal, match="Wrong password"):
        await access.sign_in("", PASSWORD, "x")
    await access.sign_in("", "another long password", "x")


@pytest.mark.parametrize("after", ["sessions.json", "password"])
async def test_a_power_cut_in_a_change_of_the_password_leaves_no_other_browser(
    secrets: Path, monkeypatch: pytest.MonkeyPatch, after: str
) -> None:
    access = Access(secrets)
    mine, lost = [await access.sign_in("", PASSWORD, name) for name in ("Desktop", "Lost laptop")]
    who = access.identify(_browser(mine))
    assert who
    write, new, stored = module.files.write, "another long password", list[str]()

    def until_the_cut(path: Path, content: str) -> None:
        if after in stored:
            raise SystemExit
        write(path, content)
        stored.append(path.name)

    monkeypatch.setattr(module.files, "write", until_the_cut)
    with suppress(SystemExit):
        await access.change_password(who, PASSWORD, new)
    monkeypatch.undo()
    again = Access(secrets)
    assert again.identify(_browser(mine)) and not again.identify(_browser(lost)), stored
    await again.sign_in("", new if "password" in stored else PASSWORD, "x")


async def test_a_password_that_cannot_be_stored_changes_nothing(secrets: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    access = Access(secrets)
    cookies = [await access.sign_in("", PASSWORD, name) for name in ("Desktop", "Laptop")]
    who = access.identify(_browser(cookies[0]))
    assert who
    write = module.files.write
    for full in ("sessions.json", "password"):

        def some(path: Path, content: str, full: str = full) -> None:
            if path.name == full:
                raise OSError(28, "No space left on device")
            write(path, content)

        monkeypatch.setattr(module.files, "write", some)
        with pytest.raises(Refusal, match="no_space"):
            await access.change_password(who, PASSWORD, "another long password")
        monkeypatch.undo()
        await access.tidy(set(), set())
        for now in (access, Access(secrets)):
            assert all(now.identify(_browser(cookie)) for cookie in cookies), full
    await access.sign_in("", PASSWORD, "x")


async def test_who_comes_with_the_old_password_during_the_change(
    secrets: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    access = Access(secrets)
    who = access.identify(_browser(await access.sign_in("", PASSWORD, "Desktop")))
    assert who
    write, late = module.files.write, list[asyncio.Task[str]]()
    loop = asyncio.get_running_loop()

    def slow(path: Path, content: str) -> None:
        if path.name == "password":  # its check begins before the new one counts, and ends after that
            asyncio.run_coroutine_threadsafe(begin(), loop).result()
        write(path, content)

    async def begin() -> None:
        late.append(asyncio.create_task(access.sign_in("", PASSWORD, "Late")))
        await asyncio.sleep(0)

    monkeypatch.setattr(module.files, "write", slow)
    await access.change_password(who, PASSWORD, "another long password")
    with suppress(Refusal):
        assert not access.identify(_browser(await late[0]))


async def test_keys_changed_at_the_same_moment(secrets: Path) -> None:
    """A double click, and two pages. What counts here and on the card is the same."""
    access = Access(secrets)
    for _ in range(20):
        which = access.keys(set())[0].id
        made = await asyncio.gather(
            access.replace_key(which), access.replace_key(which), access.new_key("x"), return_exceptions=True
        )
        keys = [key for key in made if isinstance(key, str)]
        assert len(keys) == 2 and all(_works(access, key) and _works(Access(secrets), key) for key in keys)
        gone = access.keys(set())[1]
        await asyncio.gather(access.new_key("y"), access.delete_key(gone.id), access.new_key("z"))
        for now in (access, Access(secrets)):
            assert gone.id not in [key.id for key in now.keys(set())]
        for key in access.keys(set())[1:]:
            await access.delete_key(key.id)


def _used(folder: Path, days_ago: float | None) -> None:
    file = folder / "sessions.json"
    data = json.loads(file.read_text())
    for browser in data["browsers"].values():
        browser["used"] = 0 if days_ago is None else time.time() - days_ago * 86400
    file.write_text(json.dumps(data))


async def test_a_sign_in_ends_90_days_after_its_last_use(secrets: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "clock_set", lambda: True)
    cookie = await Access(secrets).sign_in("", PASSWORD, "Desktop")
    _used(secrets, 91)
    assert Access(secrets).identify(_browser(cookie)) is None
    _used(secrets, 89)
    access = Access(secrets)
    assert access.identify(_browser(cookie))
    before = time.time() - 1  # it may be stored without the part of a second
    await access.tidy(set(), set())
    assert json.loads((secrets / "sessions.json").read_text())["browsers"].popitem()[1]["used"] > before


async def test_an_open_page_keeps_its_sign_in(secrets: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(module, "clock_set", lambda: True)
    cookie = await Access(secrets).sign_in("", PASSWORD, "Desktop")
    _used(secrets, 89)
    access = Access(secrets)
    now = clock.now()
    await access.tidy({hashlib.sha256(cookie.encode()).hexdigest()}, set())
    monkeypatch.setattr(clock, "now", lambda: now + 80 * 86400)
    await access.tidy(set(), set())
    assert access.identify(_browser(cookie))


async def test_a_clock_that_jumps_by_years_signs_nobody_out(secrets: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    is_set, now, passed = False, 1000.0, 5.0  # started in 1970
    monkeypatch.setattr(module, "clock_set", lambda: is_set)
    monkeypatch.setattr(time, "time", lambda: now)
    monkeypatch.setattr(clock, "now", lambda: passed)
    access = Access(secrets)
    cookie = await access.sign_in("", PASSWORD, "Desktop")
    is_set, now = True, 1.8e9
    await access.tidy(set(), set())
    assert access.identify(_browser(cookie))
    await access.tidy(set(), set())
    for wrong in (2.2e9, 1.0e9):  # somebody sets it so while the robot runs
        now = wrong
        assert access.identify(_browser(cookie))
        await access.tidy(set(), set())
    passed += 91 * 86400  # from the moment the clock was right, the 90 days count
    assert access.identify(_browser(cookie)) is None


async def test_a_full_card_does_not_keep_the_owner_out(secrets: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    def full(*_: object) -> None:
        raise OSError(28, "No space left on device")

    access = Access(secrets)
    monkeypatch.setattr(module.files, "write", full)
    cookie = await access.sign_in("", PASSWORD, "Desktop")
    assert access.identify(_browser(cookie))
    with pytest.raises(Refusal, match="no_space"):
        await access.replace_key(access.keys(set())[0].id)
    assert access.identify(_asks(authorization=f"Bearer {KEY}")), "the old key still works"
    with pytest.raises(Refusal, match="no longer works"):
        await access.delete_key(access.keys(set())[0].id)
    assert not _works(access, KEY), "a deleted one does not, and the answer says for how long"
    monkeypatch.undo()
    await access.tidy(set(), set())
    assert Access(secrets).identify(_browser(cookie)), "stored later"


def test_damaged_sessions(secrets: Path) -> None:
    (secrets / "sessions.json").write_text('{"format":1,"browsers":{"a"')
    assert Access(secrets).identify(_browser("x")) is None
