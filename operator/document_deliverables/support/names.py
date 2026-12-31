"""A file name that fits on disk and is unique in its folder, for every file a run lays out.

A real matter held an email attachment whose name, with the email's own name
before it, passed the file system's 255-byte limit, and laying out the matter
crashed (OSError 36). Every layout (rehearse_task.py, seat_calls.py) names its
files here, once.
"""

from __future__ import annotations

from pathlib import Path

#: Bytes for a whole name: under the usual 255-byte limit, with room for " (n)".
MAX_NAME_BYTES = 200


def _cut(text: str, limit: int) -> str:
    """``text`` cut to at most ``limit`` UTF-8 bytes, never mid-character."""
    data = text.encode("utf-8")[:limit]
    return data.decode("utf-8", "ignore").rstrip()


def fitted(name: str) -> tuple[str, str]:
    """``name``'s stem, shortened so the whole fits on disk, and its suffix."""
    plain = Path(name).name or "file"
    suffix = Path(plain).suffix if len(Path(plain).suffix.encode("utf-8")) <= 16 else ""
    stem = _cut(plain[: len(plain) - len(suffix)] if suffix else plain, MAX_NAME_BYTES - len(suffix.encode("utf-8")))
    return stem, suffix


def fit_name(folder: Path, name: str) -> Path:
    """``folder / name``, its stem shortened to fit and a " (n)" added when the folder already holds one."""
    stem, suffix = fitted(name)
    candidate = folder / f"{stem}{suffix}"
    n = 2
    while candidate.exists():
        candidate = folder / f"{stem} ({n}){suffix}"
        n += 1
    return candidate
