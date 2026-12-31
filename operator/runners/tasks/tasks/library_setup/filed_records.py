"""Every file the Operator has filed, by sha256, read from the filing records the
runner and the seat already keep (2026-12-13).

A set of form interrogatories the Operator fills carries no mark of ours (a
firm's document is the firm's), so its bytes cannot say it was ours. Before a
served copy is stocked as the firm's own (``form_stock``), its sha256 is held
against every file the Operator filed, read from the records each filing
writes:

* a work-runner job's home on the workspace: ``filed.json`` (its receipts:
  ``name``, ``file_id``, ``sha256`` per filed file, ``seat_task``) and
  ``delivered.json``;
* a seat job's directory: ``delivery.json`` (the send record's rows,
  ``tasks/filing.py`` ``SendRecord``) and ``receipts.json``;
* an export of the broker's delivered jobs: rows whose ``delivery_json``
  carries the delivered ``files`` (``drafting/deliver_by_smd.py``).

Every dict in a record that names a filed file (a ``sha256`` of 64 lowercase
hex beside a ``file_id`` or a ``name``) counts, and every filed form's
fingerprint (``propound.FINGERPRINT_KEY``, the record writer of #4611): a copy
served after the attorney dated and signed it is not our bytes, but says what
our filed form says. The Operator's only maker of
a DISC-001 is ``drafting/forms/propound.py``, which runs in the work-runner
route, so the work runner's job homes are where its filed forms are recorded.

Fails closed: a path that does not exist, no record found under the paths
given, or a record that cannot be read or parsed raises ``RecordsUnreadable``;
the caller refuses, never assumes a copy is the firm's.
"""

from __future__ import annotations

import json
import re
from pathlib import Path
from dataclasses import dataclass
from typing import Any, Iterable

from ..drafting.forms.propound import FINGERPRINT_KEY

RECORD_NAMES = frozenset({"filed.json", "delivered.json", "delivery.json", "receipts.json"})
SHA256 = re.compile(r"[0-9a-f]{64}")


class RecordsUnreadable(Exception):
    """The filing records cannot be read, so no copy can be shown not to be ours."""


def _record_files(roots: Iterable[Path]) -> list[Path]:
    out: list[Path] = []
    for root in roots:
        if not root.exists():
            raise RecordsUnreadable("a filing-record path given does not exist")
        if root.is_file():
            out.append(root)
            continue
        out += sorted(p for p in root.rglob("*") if p.name in RECORD_NAMES and p.is_file() and not p.is_symlink())
    if not out:
        raise RecordsUnreadable("no filing record was found under the paths given")
    return out


@dataclass(frozen=True)
class Filed:
    """What the records say was filed: each file's sha256, and each filed form's
    ``fill_fingerprint`` (``propound.FINGERPRINT_KEY``), which a copy served
    after the attorney dates and signs it still has."""

    sha256s: frozenset[str]
    fingerprints: frozenset[str]


def _walk(value: Any, shas: set[str], prints: set[str]) -> None:
    if isinstance(value, dict):
        sha = value.get("sha256")
        if isinstance(sha, str) and SHA256.fullmatch(sha) and ("file_id" in value or "name" in value):
            shas.add(sha)
        fp = value.get(FINGERPRINT_KEY)
        if isinstance(fp, str) and SHA256.fullmatch(fp):
            prints.add(fp)
        inner = value.get("delivery_json")
        if isinstance(inner, str) and inner.strip():
            try:
                _walk(json.loads(inner), shas, prints)
            except ValueError:
                raise RecordsUnreadable("a delivered job's delivery record does not parse") from None
        for v in value.values():
            _walk(v, shas, prints)
    elif isinstance(value, list):
        for v in value:
            _walk(v, shas, prints)


def read(roots: Iterable[Path]) -> Filed:
    """Every filed file's sha256 and every filed form's fingerprint the records under ``roots`` hold."""
    shas: set[str] = set()
    prints: set[str] = set()
    for path in _record_files(list(roots)):
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError, UnicodeDecodeError):
            raise RecordsUnreadable("a filing record cannot be read") from None
        _walk(data, shas, prints)
    return Filed(frozenset(shas), frozenset(prints))


def filed_sha256s(roots: Iterable[Path]) -> frozenset[str]:
    """The sha256 of every file the records under ``roots`` say was filed."""
    return read(roots).sha256s


__all__ = ["RECORD_NAMES", "Filed", "RecordsUnreadable", "filed_sha256s", "read"]
