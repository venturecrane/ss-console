"""The Word files an embedded OLE object (``word/embeddings/oleObject*.bin``) carries, read without trusting it.

An object Word embeds the old way is a compound file (MS-CFB): a small file system of streams. A Word file put
in one rides as a stream that is itself a Word package (``Package``), inside the packager's ``Ole10Native``
stream, or as a Word 97 file (``WordDocument``). The hidden-data reset (records_contract.borrowed) reads the
package's own parts by content type; a Word file one level down inside such an object was never read, so another
matter's data could ride in it (review of #4869, 2026-12-24). The reset cannot rewrite a compound file, so what is
found here is checked by the same rule and refused, never filed unread.

:func:`read` gives every Word package inside the object, the names of its Word 97 streams, or None when the bytes
are not a compound file this reader can walk safely (bounded: every chain is followed at most once per sector,
every size checked against the bytes held). Stdlib only, as the whole package is.
"""

from __future__ import annotations

import io
import struct
import zipfile
from dataclasses import dataclass

MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
#: The most bytes an object is read from: a larger one is not walked (and is refused by the caller).
MAX_BYTES = 64 * 1024 * 1024
_FREE, _END = 0xFFFFFFFF, 0xFFFFFFFE


class Unreadable(ValueError):
    """The bytes are not a compound file that can be walked safely."""


@dataclass(frozen=True)
class Found:
    """What an object carries: each Word package inside it (by stream name), and its Word 97 streams."""

    packages: tuple[tuple[str, bytes], ...] = ()
    word97: tuple[str, ...] = ()


def _chain(fat: list[int], start: int, limit: int) -> list[int]:
    out, seen = [], set()
    sector = start
    while sector not in (_END, _FREE):
        if sector in seen or sector >= limit or len(out) > limit:
            raise Unreadable("a sector chain loops or leaves the file")
        seen.add(sector)
        out.append(sector)
        sector = fat[sector] if sector < len(fat) else _END
    return out


def _streams(data: bytes) -> dict[str, bytes]:
    if len(data) < 512 or data[:8] != MAGIC or len(data) > MAX_BYTES:
        raise Unreadable("not a compound file")
    shift, mini_shift = struct.unpack_from("<HH", data, 30)
    if shift not in (9, 12) or mini_shift != 6:
        raise Unreadable("a sector size this reader does not walk")
    size, mini = 1 << shift, 1 << mini_shift
    n_fat, dir_start, _sig, cutoff, minifat_start, n_minifat, difat_start, n_difat = struct.unpack_from(
        "<IIIIIIII", data, 44
    )
    count = len(data) // size - 1  # the sectors after the header

    def sector(i: int) -> bytes:
        at = (i + 1) * size
        if i >= count or at + size > len(data):
            raise Unreadable("a sector past the end of the file")
        return data[at : at + size]

    difat = [v for v in struct.unpack_from("<109I", data, 76) if v not in (_FREE, _END)]
    nxt, hops = difat_start, 0
    while nxt not in (_FREE, _END) and hops <= n_difat:
        block = struct.unpack(f"<{size // 4}I", sector(nxt))
        difat += [v for v in block[:-1] if v not in (_FREE, _END)]
        nxt, hops = block[-1], hops + 1
    if len(difat) < n_fat or n_fat > count:
        raise Unreadable("the allocation table is short")
    fat = [v for s in difat[:n_fat] for v in struct.unpack(f"<{size // 4}I", sector(s))]

    def read(start: int, length: int) -> bytes:
        got = b"".join(sector(s) for s in _chain(fat, start, count))
        if length > len(got):
            raise Unreadable("a stream longer than its chain")
        return got[:length]

    directory = b"".join(sector(s) for s in _chain(fat, dir_start, count))
    entries = [directory[i : i + 128] for i in range(0, len(directory) - 127, 128)]
    if not entries:
        raise Unreadable("no directory")
    root_start, root_size = struct.unpack_from("<IQ", entries[0], 116)
    ministream = read(root_start, root_size) if root_size else b""
    minifat = []
    if n_minifat:
        raw = b"".join(sector(s) for s in _chain(fat, minifat_start, count))
        minifat = list(struct.unpack(f"<{len(raw) // 4}I", raw))
    out: dict[str, bytes] = {}
    for entry in entries[1:]:
        name_len, kind = struct.unpack_from("<HB", entry, 64)
        if kind != 2 or not 2 <= name_len <= 64:
            continue
        name = entry[: name_len - 2].decode("utf-16-le", "replace")
        start, length = struct.unpack_from("<IQ", entry, 116)
        if size == 512:  # a version 3 file keeps only the low half of a stream's size
            length &= 0xFFFFFFFF
        if length > MAX_BYTES:
            raise Unreadable("a stream larger than the object")
        if length < cutoff:
            chain = _chain(minifat, start, max(len(ministream) // mini, 1))
            got = b"".join(ministream[s * mini : (s + 1) * mini] for s in chain)
            if length > len(got):
                raise Unreadable("a small stream longer than its chain")
            out[name] = got[:length]
        else:
            out[name] = read(start, length)
    return out


def _package(stream: bytes) -> bytes | None:
    """The Word package a stream is or holds (the packager's stream wraps it in a header), None when none."""
    start = stream.find(b"PK\x03\x04")
    end = stream.rfind(b"PK\x05\x06")
    if start < 0 or end < start or end + 22 > len(stream):
        return None
    (comment,) = struct.unpack_from("<H", stream, end + 20)
    blob = stream[start : end + 22 + comment]
    try:
        with zipfile.ZipFile(io.BytesIO(blob)) as z:
            return blob if "word/document.xml" in z.namelist() else None
    except (zipfile.BadZipFile, OSError, ValueError, RuntimeError):
        return None


def read(data: bytes) -> Found | None:
    """What the object carries (module doc); None when it cannot be walked safely."""
    try:
        streams = _streams(data)
    except (Unreadable, struct.error, IndexError, OverflowError, MemoryError):
        return None
    packages = tuple((n, p) for n, s in sorted(streams.items()) if (p := _package(s)) is not None)
    return Found(packages, tuple(n for n in sorted(streams) if n == "WordDocument"))


__all__ = ["MAGIC", "MAX_BYTES", "Found", "Unreadable", "read"]
