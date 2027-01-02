"""Who is asking: password, signed-in browsers, application keys and assistant's key (section 14)."""

import asyncio
import base64
import contextlib
import hashlib
import hmac
import itertools
import json
import logging
import os
import secrets
import time
from collections.abc import Awaitable, Callable
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from pathlib import Path

from pydantic import ValidationError
from starlette.requests import HTTPConnection

from hexodus.wire import clock
from hexodus.wire.clock import is_set as clock_set
from hexodus.wire.lines import Rate
from hexodus.wire.messages import Message
from hexodus.wire.messages.common import Name
from hexodus_robot import files
from hexodus_robot.messages.http import ApplicationKey
from hexodus_robot.web.computer import network_of, own_networks
from hexodus_robot.web.connections import Who
from hexodus_robot.web.refused import Refused

COOKIE = "hexodus_browser"
COOKIE_SECONDS = 400 * 86400  # the longest a browser allows; the robot itself ends it earlier
DAY = 86400.0
UNUSED = 90 * DAY
TRIES, TRIES_SECONDS = 10, 60.0
MAX_BROWSERS = 100
MAX_KEYS = 20
HOUR = 3600.0
FIRST_KEY = "Programs"  # what the one key of an older release is called
MAX_ADDRESSES = 1000
SCRYPT_MEMORY = 64 * 1024 * 1024
CARD = "The robot could not store this. Its card may be full or damaged."

log = logging.getLogger(__name__)


def hash_password(password: str) -> str:
    """scrypt$N$r$p$SALT$HASH, the line of secrets/web/password (section 13.3)."""
    salt = os.urandom(16)
    n, r, p = 2**14, 8, 5
    found = hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=SCRYPT_MEMORY, dklen=32)
    return "$".join(["scrypt", str(n), str(r), str(p), *(base64.b64encode(b).decode() for b in (salt, found))])


def password_fits(password: str, stored: str) -> bool:
    try:
        name, n, r, p, salt, wanted = stored.split("$")
        if name != "scrypt":
            raise ValueError(name)
        right = base64.b64decode(wanted, validate=True)
        found = hashlib.scrypt(
            password.encode(),
            salt=base64.b64decode(salt, validate=True),
            n=int(n), r=int(r), p=int(p), maxmem=SCRYPT_MEMORY, dklen=len(right),
        )  # fmt: skip
    except ValueError as error:
        log.error("The stored password cannot be used: %s", type(error).__name__)
        return False
    return hmac.compare_digest(found, right)


def _digest(secret: str) -> str:
    """Keys and cookies are long and random, so a fast hash is enough."""
    return hashlib.sha256(secret.encode()).hexdigest()


def _free(name: str, taken: set[str]) -> str:
    """This name, or with a number when it is taken."""
    names = itertools.chain([name], (f"{name[:36]} {n}" for n in itertools.count(2)))
    return next(free for free in names if free not in taken)


class _Browser(Message):
    name: Name
    used: float = 0  # wall clock; 0: only used while the clock was not set


class _Browsers(Message):
    format: int = 1
    browsers: dict[str, _Browser]


class _Key(Message):
    name: Name
    created: float = 0  # wall clock; 0: not known
    used: float = 0
    file: bool = False  # it is the one in secrets/web/program-key, which older releases know and may replace


class _Keys(Message):
    format: int = 1
    keys: dict[str, _Key]  # by its digest, so that no file holds a key


def _id(digest: str) -> str:
    """What the page calls a key. It opens nothing."""
    return digest[:16]


def _told(wall: float) -> str | None:
    """RFC 3339; None for a time that nobody knows."""
    return datetime.fromtimestamp(wall, UTC).isoformat(timespec="seconds").replace("+00:00", "Z") if wall else None


class Access:
    def __init__(self, folder: Path) -> None:
        self._folder = folder
        self._password = self._read("password")
        self._keys = self._read_keys()
        self._stored = {digest: key.used for digest, key in self._keys.items()}
        self._assistant_key = self._read("assistant-key")
        self._browsers = self._read_browsers()
        self._changed = False
        self._saving = asyncio.Lock()
        self._tries: dict[str, Rate] = {}
        self._thread = ThreadPoolExecutor(1, "password")
        self._turn = asyncio.Lock()  # one check at a time for the whole robot, in the order in which they came
        self._ahead: float | None = None  # the wall clock, when it was first seen right, minus the robot's clock

    @property
    def has_password(self) -> bool:
        """Read again until there is one: the setup service writes it while this program runs."""
        self._password = self._password or self._read("password")
        return bool(self._password)

    @property
    def has_assistant(self) -> bool:
        return bool(self._assistant_key)

    def counts(self, key: str) -> bool:
        """The digest of a key that has been neither replaced nor deleted."""
        return key in self._keys

    # ------------------------------------------------------------ who asks

    def identify(self, connection: HTTPConnection) -> Who | None:
        """None: neither a known browser nor a known key."""
        scheme, _, key = connection.headers.get("authorization", "").partition(" ")
        if scheme.lower() == "bearer":
            digest = _digest(key.strip())
            if digest in self._keys:
                self._use_key(digest)
                return Who("program", "program", key=digest)
            if self._assistant_key and hmac.compare_digest(digest, self._assistant_key):
                return Who("assistant", "Assistant")
            return None
        cookie = connection.cookies.get(COOKIE)
        digest = _digest(cookie) if cookie else ""
        browser = self._browsers.get(digest)
        if browser is None or self._too_old(browser):
            return None
        self._use(digest)
        return Who("page", browser.name, digest)

    def _today(self) -> float:
        """Wall clock; 0 while nobody has set it: after a start it may be wrong by years.

        From then on the robot's own clock counts, so that a jump of the wall clock signs nobody out."""
        if self._ahead is None:
            if not clock_set():
                return 0
            self._ahead = time.time() - clock.now()
        return self._ahead + clock.now()

    def _too_old(self, browser: _Browser) -> bool:
        return browser.used > 0 and self._today() - browser.used > UNUSED

    def _use(self, digest: str) -> None:
        browser, today = self._browsers.get(digest), self._today()
        if browser and today and abs(today - browser.used) > DAY:  # once a day spares the card
            self._browsers[digest] = browser.model_copy(update={"used": today})
            self._changed = True

    def _use_key(self, digest: str) -> None:
        if (key := self._keys.get(digest)) and (today := self._today()):
            self._keys[digest] = key.model_copy(update={"used": today})

    async def tidy(self, open_pages: set[str], open_keys: set[str]) -> None:
        """Now and then: an open page keeps its sign-in, an unused one runs out. A key never runs out."""
        for digest in open_keys:
            self._use_key(digest)
        if any(abs(key.used - self._stored.get(d, 0)) > HOUR for d, key in self._keys.items()):  # spares the card
            with contextlib.suppress(Refused):  # the next time, then
                async with self._saving:
                    await self._save_keys(self._keys)
        for digest in open_pages:
            self._use(digest)
        for digest in [d for d, b in self._browsers.items() if self._too_old(b)]:
            del self._browsers[digest]
            self._changed = True
        if self._changed:
            await self._save_browsers()

    # ------------------------------------------------------------ password

    async def _check(self, address: str, password: str, gone: Callable[[], Awaitable[bool]] | None = None) -> bool:
        """Nobody is refused because others are waiting: many addresses would then keep the owner out. How many can
        wait is limited by the open connections (door.py), because nothing is checked for somebody who has gone."""
        if not self.has_password:
            text = "No password is set. Set one in the setup file on the robot's card, then restart the robot."
            raise Refused("not_signed_in", text)
        async with self._turn:
            if gone and await gone():
                raise Refused("busy")
            self.count_try(address)
            stored = self._password
            fits = await asyncio.get_running_loop().run_in_executor(self._thread, password_fits, password, stored)
            return fits and stored == self._password  # it may have been changed meanwhile

    def count_try(self, address: str) -> None:
        """Of a password, or of the code of the first setup. Raises Refused."""
        if not self._rate(address).ok():
            raise Refused("busy", "Too many tries. Try again in 1 minute.")

    def _rate(self, address: str) -> Rate:
        """One for each address. For IPv6 from elsewhere one for each network, because a computer has many addresses in
        it. Not so at home: there the owner's computer and that of a guest are in the same one."""
        network = network_of(address)
        if network not in own_networks():
            address = network
        rate = self._tries.pop(address, None) or Rate(TRIES, TRIES_SECONDS)
        self._tries[address] = rate  # the latest stands last
        if len(self._tries) > MAX_ADDRESSES:
            del self._tries[next(iter(self._tries))]
        return rate

    async def sign_in(
        self,
        address: str,
        password: str,
        name: str,
        before: str = "",
        gone: Callable[[], Awaitable[bool]] | None = None,
    ) -> str:
        """The new cookie. `before`: the sign-in of the same browser that it replaces. `gone`: whether whoever asks
        waits no longer."""
        if not await self._check(address, password, gone):
            log.warning("A sign-in from %s had a wrong password", address or "the local socket")
            raise Refused("not_signed_in", "Wrong password.")
        return await self.let_in(name, before)

    async def let_in(self, name: str, before: str = "") -> str:
        """The new cookie of a browser that has proved who it is."""
        self._browsers.pop(before, None)
        if len(self._browsers) >= MAX_BROWSERS:
            del self._browsers[min(self._browsers, key=lambda d: self._browsers[d].used)]
        cookie = secrets.token_urlsafe(32)
        self._browsers[_digest(cookie)] = _Browser(name=self._free(name), used=self._today())
        await self._save_browsers()
        return cookie

    def _free(self, name: str, own: str = "") -> str:
        """This name, or with a number when another browser has it: by their names people tell computers apart."""
        return _free(name, {b.name for digest, b in self._browsers.items() if digest != own})

    async def sign_out(self, browser: str) -> None:
        """Raises Refused when only this program forgets it, and not the card."""
        self._browsers.pop(browser, None)
        if not await self._save_browsers():
            raise Refused(
                "no_space",
                "You are signed out, but the robot couldn't save that: its SD card may be full or damaged. After its "
                "next start, a copy of this browser's cookie works again. Once the card works, change the password: "
                "that signs out every browser.",
            )

    async def change_password(self, who: Who, current: str, new: str) -> None:
        """Signs out all other browsers."""
        if not await self._check(f"change by {who.browser}", current):
            raise Refused("not_allowed", "Wrong password.")
        stored = await asyncio.get_running_loop().run_in_executor(self._thread, hash_password, new)
        async with self._saving:
            self._changed = True  # until both are stored: after a refusal the others are still signed in
            # The others go first. A power cut before the second file leaves the old password and nobody else signed in.
            await self._write("sessions.json", self._text(who.browser))
            await self._write("password", stored)
            self._password = stored
            self._browsers = {d: b for d, b in self._browsers.items() if d == who.browser}

    async def rename(self, who: Who, name: str) -> None:
        if browser := self._browsers.get(who.browser):
            self._browsers[who.browser] = browser.model_copy(update={"name": self._free(name, who.browser)})
            await self._save_browsers()

    # ------------------------------------------------------------ application keys

    def keys(self, open_keys: set[str]) -> list[ApplicationKey]:
        """In the order in which they were made. One with an open connection is in use now."""
        for digest in open_keys:
            self._use_key(digest)
        return [
            ApplicationKey(id=_id(d), name=k.name, created=_told(k.created), used=_told(k.used))
            for d, k in self._keys.items()
        ]

    def _key(self, which: str) -> str:
        """Its digest. Raises Refused."""
        if found := next((digest for digest in self._keys if _id(digest) == which), None):
            return found
        raise Refused("not_supported", "There is no such key. It may have been deleted.")

    async def new_key(self, name: str) -> str:
        async with self._saving:
            if len(self._keys) >= MAX_KEYS:
                raise Refused("busy", f"The robot keeps {MAX_KEYS} keys at most. Delete one first.")
            key = secrets.token_urlsafe(32)
            made = _Key(name=_free(name, {k.name for k in self._keys.values()}), created=self._today())
            await self._save_keys(self._keys | {_digest(key): made})
        return key

    async def replace_key(self, which: str) -> str:
        """Another key of the same name, in its place. The old one counts no more."""
        async with self._saving:  # of two at a time the second finds the first one's key gone
            old, key = self._key(which), secrets.token_urlsafe(32)
            made = _digest(key), _Key(name=self._keys[old].name, created=self._today())
            await self._save_keys(dict(made if digest == old else (digest, k) for digest, k in self._keys.items()))
        return key

    async def delete_key(self, which: str) -> None:
        """It counts no more, also when the card takes no more writes: then this raises Refused and says so."""
        async with self._saving:
            digest = self._key(which)
            self._keys = {d: key for d, key in self._keys.items() if d != digest}
            try:
                await self._save_keys(self._keys)
            except Refused:
                text = (
                    "The key no longer works, but the robot could not store that: its card may be full or damaged. "
                    "After its next start the key works again. Delete it again when the card is repaired."
                )
                raise Refused("no_space", text) from None

    async def _save_keys(self, keys: dict[str, _Key]) -> None:
        """To be called with _saving held. They count once they are stored."""
        text = json.dumps({"format": 1, "keys": {digest: key.model_dump() for digest, key in keys.items()}})
        await self._write("keys.json", text)
        self._keys, self._stored = keys, {digest: key.used for digest, key in keys.items()}
        if not any(key.file for key in keys.values()):  # the key of an older release is replaced or deleted
            try:
                await asyncio.to_thread(self._drop_first_key)
            except OSError as error:
                log.error("secrets/web/program-key cannot be deleted: %s", error)
                raise Refused("no_space", CARD) from None

    def _drop_first_key(self) -> None:
        file = self._folder / "program-key"
        if file.exists():
            file.unlink()
            files.sync_folder(self._folder)

    # ------------------------------------------------------------ files

    def _read(self, name: str) -> str:
        try:
            return (self._folder / name).read_text(encoding="utf-8").strip()
        except FileNotFoundError:
            return ""
        except (OSError, UnicodeDecodeError) as error:
            log.error("secrets/web/%s cannot be read: %s", name, error)
            return ""

    def _read_browsers(self) -> dict[str, _Browser]:
        text = self._read("sessions.json")
        try:
            return dict(_Browsers.model_validate_json(text).browsers) if text else {}
        except ValidationError:
            log.error("secrets/web/sessions.json is damaged. Every browser must sign in again")
            return {}

    def _read_keys(self) -> dict[str, _Key]:
        """The list, and the one key of an older release. That file decides about that key: the older release may have
        run again meanwhile and made another one, and then the one before must not come back."""
        text, first = self._read("keys.json"), self._read("program-key")
        try:
            keys = dict(_Keys.model_validate_json(text).keys) if text else {}
        except ValidationError:
            log.error("secrets/web/keys.json is damaged. Make new application keys")
            keys = {}
        keys = {digest: key for digest, key in keys.items() if not key.file or digest == first}
        if first and first not in keys:
            keys = {first: _Key(name=_free(FIRST_KEY, {k.name for k in keys.values()}), file=True)} | keys
        return keys

    async def _write(self, name: str, text: str) -> None:
        try:
            await asyncio.to_thread(files.write, self._folder / name, text + "\n")
        except OSError as error:
            log.error("secrets/web/%s cannot be written: %s", name, error)
            raise Refused("no_space", CARD) from None

    def _text(self, only: str = "") -> str:
        kept = {d: b.model_dump() for d, b in self._browsers.items() if only in ("", d)}
        return json.dumps({"format": 1, "browsers": kept})

    async def _save_browsers(self) -> bool:
        """False when the card did not take it. A full one does not keep the owner out: the sign-in then lasts until
        this program restarts."""
        stored = True
        async with self._saving:
            self._changed = False  # a browser that is used meanwhile sets it again
            try:
                await self._write("sessions.json", self._text())
            except Refused:
                self._changed, stored = True, False
        return stored
