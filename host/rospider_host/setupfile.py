"""Reads setup.toml, the file the owner fills in on the card (ARCHITECTURE.md, 13.1), and finds every mistake in it.

A mistake names line and reason, never the text of the line: it may be a password.
"""

import re
import tomllib
from dataclasses import dataclass, field
from typing import Any, NamedTuple, cast

from rospider_host.files import ToolFailed, run

NAME = "setup.toml"
SHORTEST_PASSWORD, LONGEST_PASSWORD = 15, 1024
KEY_TYPES = {
    "ssh-ed25519",
    "ssh-rsa",
    "ecdsa-sha2-nistp256",
    "ecdsa-sha2-nistp384",
    "ecdsa-sha2-nistp521",
    "sk-ssh-ed25519@openssh.com",
    "sk-ecdsa-sha2-nistp256@openssh.com",
}
KNOWN = {"format", "name", "web_server", "sign_in_password", "ssh_keys", "assistant_key", "wifi"}
KNOWN_WIFI = {"network", "password", "country", "forget", "only_cable"}
OLD_NAMES = {"page": "web_server", "page_password": "sign_in_password"}  # they still work, and result.txt says so
SECRETS = (("sign_in_password",), ("page_password",), ("wifi", "password"))
ROWS = ("1234567890" * 3, "qwertyuiopasdfghjklzxcvbnm", "abcdefghijklmnopqrstuvwxyz")  # keys side by side
# Passwords that stand in our own texts, so everybody knows them. Compared without spaces and hyphens.
PRINTED = {"maplerivercandlefox", "fourwordsareeasytoremember", "correcthorsebatterystaple"}
# One string of TOML in any of its four forms, or a comment, which is skipped.
STRING = re.compile(
    r'"""(?:\\.|[^\\])*?"{3,5}|' r"'''.*?'{3,5}|" r'"(?:\\.|[^"\\\n])*"|' r"'[^'\n]*'|" r"(?P<comment>#[^\n]*)",
    re.DOTALL,
)


class Mistake(NamedTuple):
    line: int | None
    reason: str
    short: str = "see result.txt"  # for the robot's display, at most 18 signs

    def __str__(self) -> str:
        return f"{NAME}, line {self.line}: {self.reason}" if self.line else f"{NAME}: {self.reason}"


class Refused(Exception):
    """Nothing of the file is used."""

    def __init__(self, mistakes: list[Mistake]) -> None:
        super().__init__("\n".join(map(str, mistakes)))
        self.mistakes = mistakes


@dataclass(frozen=True)
class Wifi:
    network: str
    password: str  # empty: as before
    country: str


@dataclass(frozen=True)
class Setup:
    """None, and an empty name or password: nothing changes."""

    name: str = ""
    web_server: bool | None = None
    sign_in_password: str = field(default="", repr=False)
    ssh_keys: list[str] | None = None
    assistant_key: str | None = None  # empty: no assistant
    wifi: Wifi | None = field(default=None, repr=False)
    forget: tuple[str, ...] = ()  # names of known Wi-Fis that go
    only_cable: bool = False  # the last one may go too, also for one that was never tried
    old_names: tuple[str, ...] = ()  # which of OLD_NAMES the file has


def decode(raw: bytes) -> str:
    try:
        return raw.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        line = raw[: error.start].count(b"\n") + 1
        raise Refused([Mistake(line, "is not plain text (UTF-8)", "not plain text")]) from None


def parse(text: str) -> dict[str, Any]:
    try:
        return tomllib.loads(text)
    except tomllib.TOMLDecodeError as error:
        place = re.search(r"at line (\d+)", str(error))
        line = int(place[1]) if place else text.count("\n") + 1
        reason = "cannot be understood. A text stands in double quotation marks; every name stands once"
        raise Refused([Mistake(line, reason, "quotation marks?")]) from None
    except (ValueError, RecursionError):  # not said by TOML but by Python, and without a line
        raise Refused([Mistake(None, "a number is too long, or brackets are nested too deeply")]) from None


def line_of(text: str, *path: str) -> int | None:
    """The line on which a name stands. For [wifi] and its names also in the other ways TOML can write them."""
    table = ""
    for number, line in enumerate(text.splitlines(), 1):
        if header := re.match(r"\s*\[\s*([^\]]*?)\s*\]", line):
            table = header[1].strip("\"'")
            if (table,) == path:
                return number
        name = re.match(r"\s*([\w.\"' -]+?)\s*=", line)
        if name:
            found = tuple(part.strip(" \"'") for part in name[1].split("."))
            if ((table, *found) if table else found) == path:
                return number
            if not table and found == path[:1]:  # wifi = { password = ... }
                return number
    return None


def read(raw: bytes) -> tuple[Setup, str]:
    """The checked content and the text it stood in. Raises Refused with every mistake."""
    text = decode(raw)
    return understand(parse(text), text), text


def understand(data: dict[str, Any], text: str = "") -> Setup:
    """The one check of all values, for the file and for what is typed in a browser (network.py). `text`: where the
    lines are looked up. Raises Refused with every mistake."""
    wrong: list[Mistake] = []
    old_names = tuple(name for name in OLD_NAMES if name in data)
    called = {OLD_NAMES[name]: name for name in old_names}
    for new, old in called.items():
        if new in data:
            wrong.append(Mistake(line_of(text, old), f"{old} is the old name of {new}. Keep only one of them"))
        data = {new if name == old else name: value for name, value in data.items() if name != new}

    def mistake(reason: str, *path: str, short: str = "see result.txt") -> None:
        path = (called.get(path[0], path[0]), *path[1:])
        wrong.append(Mistake(line_of(text, *path), f"{'.'.join(path)} {reason}", short))

    def get[T](kind: type[T], default: T | None, *path: str) -> T | None:
        table: dict[str, Any] = data if len(path) == 1 else data["wifi"]
        value = table.get(path[-1], default)
        if value is default or type(value) is kind:
            return value
        expected = {"str": "a text in quotation marks", "bool": "true or false", "list": "a list", "dict": "a table"}
        mistake(f"must be {expected[kind.__name__]}", *path)
        return default

    for name in sorted(data.keys() - KNOWN):
        mistake("is not a known name", name, short="unknown name")
    if "format" not in data:
        wrong.append(Mistake(None, "the line format = 1 is missing", "format is missing"))
    elif type(data["format"]) is not int or data["format"] != 1:
        mistake("must be 1", "format", short="format must be 1")

    name = get(str, "", "name") or ""
    if name and not re.fullmatch(r"[a-z0-9]([a-z0-9-]{0,30}[a-z0-9])?", name):
        reason = "may have small letters, digits and hyphens, at most 32, and no hyphen at the ends"
        mistake(reason, "name", short="name not allowed")
    web_server = get(bool, None, "web_server")
    password = get(str, "", "sign_in_password") or ""
    if password and len(password) < SHORTEST_PASSWORD:
        mistake(f"has fewer than {SHORTEST_PASSWORD} characters", "sign_in_password", short="password too short")
    elif len(password) > LONGEST_PASSWORD:
        mistake(f"has more than {LONGEST_PASSWORD} characters", "sign_in_password", short="password too long")
    elif password and (reason := too_easy(password)):
        mistake(reason, "sign_in_password", short="password too easy")

    keys = cast(list[str] | None, get(list, None, "ssh_keys"))
    for number, key in enumerate(keys or [], 1):
        if reason := wrong_key(key):
            mistake(f"number {number} {reason}", "ssh_keys", short="wrong SSH key")
    assistant = get(str, None, "assistant_key")
    if assistant and (reason := wrong_key(assistant)):
        mistake(reason, "assistant_key", short="wrong SSH key")

    wifi, forget, only_cable = None, list[object](), False
    if get(dict, None, "wifi") is not None:
        for name_ in sorted(data["wifi"].keys() - KNOWN_WIFI):
            mistake("is not a known name", "wifi", name_, short="unknown name")
        network = get(str, "", "wifi", "network") or ""
        secret = get(str, "", "wifi", "password") or ""
        country = get(str, "", "wifi", "country") or ""
        if len(network.encode("utf-8", "replace")) > 32 or not network.isprintable():
            reason = "has more than 32 bytes, or a character that cannot be printed"
            mistake(reason, "wifi", "network", short="Wi-Fi name?")
        if secret and not re.fullmatch(r"[ -~]{8,63}|[0-9a-fA-F]{64}", secret):
            reason = "must have 8 to 63 letters, digits and signs of a plain keyboard"
            mistake(reason, "wifi", "password", short="Wi-Fi password?")
        if country and not re.fullmatch("[A-Z]{2}", country):
            mistake('must be two capital letters, for example "US"', "wifi", "country", short="country?")
        if secret and not network:
            mistake("is given without a network", "wifi", "password", short="no Wi-Fi name")
        if network:
            wifi = Wifi(network, secret, country)
        forget = cast(list[object], get(list, [], "wifi", "forget") or [])
        only_cable = bool(get(bool, False, "wifi", "only_cable"))
        for number, name_ in enumerate(forget, 1):
            if not isinstance(name_, str) or not name_:
                mistake(f"number {number} must be the name of a Wi-Fi in quotation marks", "wifi", "forget")
        if network and network in forget:
            mistake("names the Wi-Fi that shall also be joined", "wifi", "forget")
    if wrong:
        raise Refused(wrong)
    return Setup(name, web_server, password, keys, assistant, wifi, tuple(map(str, forget)), only_cable, old_names)


def only_signs(text: str) -> str:
    """Small letters and digits: how two passwords or codes are compared when case, spaces and hyphens do not count."""
    return re.sub(r"[\W_]", "", text.casefold())


def too_easy(password: str, *known: str) -> str:
    """Why others would guess it first. `known`: the robot's name, and the codes on its display."""
    plain = only_signs(password)
    if len(set(password)) == 1 or len(set(plain)) == 1:
        return "is one character repeated"
    if plain and plain in (plain + plain)[1:-1]:
        return "is a shorter text repeated, which others try first"
    if plain and any(plain in row for row in ROWS):
        return "goes along the keys or the alphabet, which others try first"
    if plain in PRINTED:
        return "is printed in our guide, so others know it too"
    if plain and plain in {only_signs(word) for word in known if word}:
        return "is the robot's name or its code, so others know it too"
    return ""


def wrong_key(key: object) -> str:
    """Why this is not one public SSH key. Options before the key are refused: they could undo our own."""
    if not isinstance(key, str):
        return "must be a text in quotation marks"
    words = key.split()
    if "PRIVATE" in key:
        return "is a private key. Give the public one, from the file that ends in .pub"
    if len(words) < 2 or words[0] not in KEY_TYPES or not key.isprintable():
        return "is not a public SSH key: one line that begins with ssh-ed25519, ssh-rsa or ecdsa-"
    try:
        run("ssh-keygen", "-l", "-f", "-", give=f"{words[0]} {words[1]}\n")
    except ToolFailed:
        return "is damaged. Copy the whole line from the file that ends in .pub"
    return ""


def fingerprints(text: str) -> set[str]:
    """Of all public keys in a text of lines, whatever stands before or after them."""
    try:
        return {line.split()[1] for line in run("ssh-keygen", "-l", "-f", "-", give=text).splitlines()}
    except ToolFailed:  # there is no key in it
        return set()


class Blanks(NamedTuple):
    """The file without its passwords, in two forms."""

    same_length: bytes  # to write over the old bytes where they lie
    spans: list[tuple[int, int]]  # where it differs from the original
    short: bytes  # to keep


def blank(raw: bytes) -> Blanks:
    """Finds the passwords without knowing how TOML may write them: a string is one of them when emptying it
    empties exactly that value and nothing else."""
    start = len(raw) - len(raw.removeprefix(b"\xef\xbb\xbf"))
    text = decode(raw)
    data = tomllib.loads(text)
    spans: list[tuple[int, int]] = []
    for path in SECRETS:
        wanted = tomllib.loads(text)
        table = wanted if len(path) == 1 else wanted.get(path[0], {})
        if not table.get(path[-1]):
            continue
        table[path[-1]] = ""
        for found in STRING.finditer(text):
            if found["comment"] is not None:
                continue
            a, b = found.span()
            try:
                emptied = tomllib.loads(text[:a] + '""' + text[b:])
            except tomllib.TOMLDecodeError:
                continue
            if emptied == wanted:
                spans.append((start + len(text[:a].encode()), start + len(text[:b].encode())))
                break
        else:
            raise ValueError(f"{'.'.join(path)} cannot be found in the file")
    assert tomllib.loads(text) == data
    same, short, end = bytearray(raw), b"", 0
    for a, b in sorted(spans):
        same[a:b] = b'""' + b" " * (b - a - 2)
        short += raw[end:a] + b'""'
        end = b
    return Blanks(bytes(same), sorted(spans), short + raw[end:])


def half_erased(raw: bytes, blanks: Blanks) -> bool:
    """Whether a power cut stopped the overwriting: outside the passwords the file is the same, inside it is not a
    file any more, or the passwords are gone already."""
    if len(raw) != len(blanks.same_length):
        return False
    outside, end = True, 0
    for a, b in [*blanks.spans, (len(raw), len(raw))]:
        outside = outside and raw[end:a] == blanks.same_length[end:a]
        end = b
    if not outside:
        return False
    try:
        data = tomllib.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, tomllib.TOMLDecodeError):
        return True
    return not (data.get("sign_in_password") or data.get("page_password")) and not data.get("wifi", {}).get("password")
