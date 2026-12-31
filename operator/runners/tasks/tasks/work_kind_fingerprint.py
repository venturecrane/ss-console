"""This seat's own fingerprint for each lane: ``<jobs bundle>/kind-fingerprints.json``.

A JSON object ``{"<lane>": "<hex>"}`` keyed by the daemon's lane names
(``medchron``, ``drafting`` ...), written into the jobs bundle when it is built.
Two bundles whose fingerprints for a lane are equal run that lane's job the
same way, so a job paused under one resumes correctly under the other.

The release tool names, in the quiesce marker's ``drain`` key, the fingerprint
each lane will have after the release (``release_drain.py``). A running job
pauses for the release only when that equals this seat's own. NONE NEVER
MATCHES: a bundle built before fingerprints existed, an unreadable file, or a
lane the file does not name answers None, and that seat's job runs on while the
release waits, as every release did before.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from . import seat_layout

ENV = "SMD_KIND_FINGERPRINTS"
NAME = "kind-fingerprints.json"


def path() -> Path:
    return Path(os.environ.get(ENV) or Path(seat_layout.TASKS_BUNDLE) / NAME)


def own(work_kind: str) -> str | None:
    """The fingerprint this seat's bundle carries for ``lane``, or None."""
    try:
        doc = json.loads(path().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    fp = doc.get(work_kind) if isinstance(doc, dict) else None
    return fp if isinstance(fp, str) and fp.strip() else None


__all__ = ["ENV", "NAME", "own", "path"]
