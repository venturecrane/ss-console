"""The seat's customer.yaml, parsed once per version of the file (2026-12-31).

Every policy read parses this file, and the pre-tool check reads it at least twice
per tool call. The file is about 100 KB and a parse is pure CPU, so on a seat whose
CPU is throttled the parse alone could hold a tool call past the time Hermes gives
a pre-tool hook.

:func:`read` keeps the parsed document for as long as the file on disk is the same
one: its path, device, inode, size, modification time and change time. Any of those
moving means a new read. A read that fails keeps nothing and raises, so a missing or
broken file is never hidden by an earlier good one. Each caller gets its own copy,
so nothing a caller does to the document reaches the next reader.
"""

from __future__ import annotations

import copy
import os
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import IO, Any

#: A file changed this recently is parsed but not kept: a filesystem stamps times in
#: ticks (a few ms), so a second write inside one tick could leave every stamp as it was.
_SETTLE_SECONDS = 0.1
#: How many files are kept. A seat has one; tests and tools read a few.
_MAX_FILES = 8

_Stamp = tuple[int, int, int, int, int]
_kept: dict[tuple[str, Callable[..., Any]], tuple[_Stamp, Any]] = {}
#: Held across the parse, so calls that arrive together share one parse.
_lock = threading.Lock()


def _stamp(st: os.stat_result) -> _Stamp:
    return (st.st_dev, st.st_ino, st.st_size, st.st_mtime_ns, st.st_ctime_ns)


def read(path: str | os.PathLike[str], parse: Callable[[IO[str]], Any]) -> Any:
    """What ``parse`` (``seat_config.parse``) makes of the file at ``path``.

    Raises what opening the file or ``parse`` raises."""
    key = (os.path.abspath(path), parse)
    with _lock:
        kept = _kept.get(key)
        if kept is not None:
            try:
                current = _stamp(os.stat(path))
            except OSError:
                current = None  # the open below says what is wrong, in its own words
            if current == kept[0]:
                return copy.deepcopy(kept[1])
            del _kept[key]
        with Path(path).open() as handle:
            before = os.fstat(handle.fileno())
            doc = parse(handle)
            after = os.fstat(handle.fileno())
        changed_at = max(after.st_mtime, after.st_ctime)
        if _stamp(before) == _stamp(after) and time.time() - changed_at > _SETTLE_SECONDS:
            while len(_kept) >= _MAX_FILES:
                del _kept[next(iter(_kept))]
            _kept[key] = (_stamp(after), doc)
            return copy.deepcopy(doc)
        return doc


__all__ = ["read"]
