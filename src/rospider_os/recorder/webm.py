"""A video file (WebM) of VP8 pictures that can be read up to its last two seconds whatever happens.

The file grows by one whole cluster at a time, some pictures of which the first can be shown alone. What only a finished
file can tell, its length and where to jump to, is added by `complete`, which needs nothing but the file. So the end of
a video and the repair after a power cut are the same work.
"""

import os
import struct
import zlib
from collections.abc import Iterator
from pathlib import Path
from typing import IO, NamedTuple

EBML, SEGMENT, SEEK_HEAD, SEEK, SEEK_ID, SEEK_AT = 0x1A45DFA3, 0x18538067, 0x114D9B74, 0x4DBB, 0x53AB, 0x53AC
INFO, DURATION, TRACKS, CLUSTER, CUES, VOID = 0x1549A966, 0x4489, 0x1654AE6B, 0x1F43B675, 0x1C53BB6B, 0xEC
TIME, BLOCK, SUM = 0xE7, 0xA3, 0xBF
UNKNOWN = b"\x01\xff\xff\xff\xff\xff\xff\xff"  # the size of a segment that is still growing
LAST_SHOWN = 100  # milliseconds that the last picture stays


class Picture(NamedTuple):
    at: int  # milliseconds from the start of the video
    data: bytes


class Damaged(Exception):
    """This is no video of ours, or it holds not one picture."""


def _number(value: int) -> bytes:
    return value.to_bytes(max(1, (value.bit_length() + 7) // 8))


def _element(name: int, content: bytes) -> bytes:
    return _number(name) + (len(content) | 1 << 56).to_bytes(8) + content


def _short(name: int, content: bytes) -> bytes:
    """With a size of one byte: for places that are filled later."""
    return _number(name) + bytes([0x80 | len(content)]) + content


def head(width: int, height: int) -> bytes:
    """What the file begins with. Empty places wait for the length and for the list of places to jump to."""
    about = {0x4286: 1, 0x42F7: 1, 0x42F2: 4, 0x42F3: 8}
    ebml = b"".join(_element(name, _number(value)) for name, value in about.items())
    ebml += _element(0x4282, b"webm") + _element(0x4287, _number(2)) + _element(0x4285, _number(2))
    info = _element(0x2AD7B1, _number(1_000_000))  # nanoseconds in one unit of time
    info += _element(0x4D80, b"rospider-os") + _element(0x5741, b"rospider-os") + _short(VOID, bytes(9))
    picture = _element(0xB0, _number(width)) + _element(0xBA, _number(height))
    track = b"".join(_element(name, _number(value)) for name, value in {0xD7: 1, 0x73C5: 1, 0x83: 1, 0x9C: 0}.items())
    track += _element(0x86, b"V_VP8") + _element(0xE0, picture)
    parts = _short(VOID, bytes(24)) + _element(INFO, info) + _element(TRACKS, _element(0xAE, track))
    return _element(EBML, ebml) + _number(SEGMENT) + UNKNOWN + parts


def cluster(pictures: list[Picture]) -> bytes:
    """The first picture must be one that can be shown alone; the last comes less than 32 seconds after it."""
    start = pictures[0].at
    content = _element(TIME, _number(start))
    for i, (at, data) in enumerate(pictures):
        content += _element(BLOCK, b"\x81" + struct.pack(">hB", at - start, 0 if i else 0x80) + data)
    return _element(CLUSTER, _short(SUM, zlib.crc32(content).to_bytes(4, "little")) + content)


class _Found(NamedTuple):
    name: int
    start: int
    content: int
    end: int


def _elements(file: IO[bytes], at: int, end: int) -> Iterator[_Found]:
    """The elements that lie whole between two places."""
    while at < end:
        file.seek(at)
        raw = file.read(12)
        length = 9 - raw[0].bit_length() if raw and raw[0] else 9  # of the name
        if length > 4 or len(raw) <= length or not raw[length]:
            return
        size = 9 - raw[length].bit_length()
        found = raw[length : length + size]
        content = at + length + size
        stop = end if found == UNKNOWN else content + (int.from_bytes(found) & ((1 << 7 * size) - 1))
        if len(found) < size or stop > end:
            return
        yield _Found(int.from_bytes(raw[:length]), at, content, stop)
        at = stop


def _times(file: IO[bytes], found: _Found) -> tuple[int, int] | None:
    """When a cluster begins and when its last picture comes. None: it is damaged."""
    file.seek(found.content)
    whole = file.read(found.end - found.content)
    if whole[:6] != _short(SUM, zlib.crc32(whole[6:]).to_bytes(4, "little")):
        return None
    start = last = None
    for part in _elements(file, found.content + 6, found.end):
        file.seek(part.content)
        if part.name == TIME and part.end - part.content <= 8:
            start = int.from_bytes(file.read(part.end - part.content))
        elif part.name == BLOCK and start is not None and part.end - part.content > 4:
            last = start + struct.unpack(">h", file.read(4)[1:3])[0]
    return None if start is None or last is None else (start, last)


def _segment(file: IO[bytes]) -> _Found:
    end = file.seek(0, os.SEEK_END)
    found = list(_elements(file, 0, end))
    if [f.name for f in found[:2]] != [EBML, SEGMENT]:
        raise Damaged
    return found[1]


def seconds(path: Path) -> float | None:
    """The length of a finished video; None for one that is not. Raises Damaged and OSError."""
    with path.open("rb") as file:
        segment = _segment(file)
        for part in _elements(file, segment.content, segment.end):
            if part.name == INFO:
                for field in _elements(file, part.content, part.end):
                    if field.name == DURATION:
                        file.seek(field.content)
                        return struct.unpack(">d", file.read(8))[0] / 1000
            if part.name == CLUSTER:
                break
    return None


def complete(path: Path) -> float:
    """Finishes a video, or repairs one that was cut off. Returns its length. Raises Damaged and OSError.

    What is damaged at its end is cut away. The length is written last: a file that has one is finished.
    """
    with path.open("r+b") as file:
        segment = _segment(file)
        empty: dict[str, int] = {}
        jumps = b""
        last, at = None, segment.content
        for part in _elements(file, segment.content, file.seek(0, os.SEEK_END)):
            if part.name == VOID:
                empty["jumps"] = part.start
            elif part.name == INFO:
                fields = _elements(file, part.content, part.end)
                empty["length"] = next((f.start for f in fields if f.name in (VOID, DURATION)), 0)
            elif part.name == CLUSTER and (times := _times(file, part)):
                last = times[1]
                place = _element(0xF7, _number(1)) + _element(0xF1, _number(part.start - segment.content))
                jumps += _element(0xBB, _element(0xB3, _number(times[0])) + _element(0xB7, place))
            elif part.name not in (TRACKS, SEEK_HEAD):
                break
            at = part.end
        if last is None or not empty.get("length"):
            raise Damaged
        file.seek(at)
        file.truncate()
        file.write(_element(CUES, jumps))
        end = file.tell()
        file.flush()
        os.fsync(file.fileno())
        if "jumps" in empty:
            file.seek(empty["jumps"])
            where = _short(SEEK_ID, _number(CUES)) + _short(SEEK_AT, (at - segment.content).to_bytes(8))
            file.write(_short(SEEK_HEAD, _short(SEEK, where)))
        file.seek(segment.content - len(UNKNOWN))
        file.write((end - segment.content | 1 << 56).to_bytes(8))
        file.flush()
        os.fsync(file.fileno())
        file.seek(empty["length"])
        file.write(_short(DURATION, struct.pack(">d", last + LAST_SHOWN)))
        file.flush()
        os.fsync(file.fileno())
    return (last + LAST_SHOWN) / 1000
